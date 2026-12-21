"""Fill the cable route proxy (C5, `route_corridor`) on every stored site from its geometry, no new search.

Only `detail.features.route_corridor` changes: the score, profiles and `site_history` stay as they are. Sites
are taken powiat by powiat, in `site_id` order, a page per short transaction, so a backfill never holds locks
while it computes. The powiat's BDOT10k zip (built-up land and forest) is read once per powiat; a powiat
without a stored zip is skipped and reported, and its next search fills the fact. A site that already holds
the key is skipped unless `refresh` is set (then one with the same fact is not rewritten), so a rerun
continues where the last stopped. `limit` stops after about that many written sites; run large rewrites in
batches with a `VACUUM` of `sites` between them (docs/RUNBOOK.md).
"""

from __future__ import annotations

import gc
import json
import logging
import time
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import Any

from shapely import wkb
from sqlalchemy import text

from dclh_pipeline.backfill import PAGE as _FULL_PAGE
from dclh_pipeline.backfill import fact_json
from dclh_pipeline.backfill_buildings import _local_zip, powiat_snapshots
from dclh_pipeline.config import load_scoring, load_sources
from dclh_pipeline.db import session_scope
from dclh_pipeline.layers import AreaLayers, build_route_layers, load_static_layers, powiat_unit
from dclh_pipeline.model.features import GeomIndex, Layer, route_corridor_fact
from dclh_pipeline.model.provenance import Confidence
from dclh_pipeline.settings import get_settings
from dclh_pipeline.snapshots import SnapshotStore
from dclh_pipeline.sources.bdot10k import Bdot10kConnector

log = logging.getLogger(__name__)

PAGE = min(_FULL_PAGE, 500)  # sites per page and transaction; the route layers, not the rows, are the load
KEY = "route_corridor"

_UPDATE = text(
    "UPDATE sites SET detail = jsonb_set(detail, '{features,route_corridor}', CAST(:fact AS jsonb)) "
    "WHERE site_id = :site_id"
)


@dataclass
class RouteBackfillStats:
    sites: int = 0
    written: int = 0
    missing: int = 0  # sites for which the fact came out missing (stored as JSON null)
    powiats: int = 0
    skipped_powiats: int = 0  # a powiat with no PRG unit or no stored BDOT10k zip
    load_s: float = 0.0  # reading the BDOT10k zips, summed over powiats
    compute_s: float = 0.0  # the fact itself, summed over sites

    @property
    def ms_per_site(self) -> float:
        return 1000.0 * self.compute_s / self.sites if self.sites else 0.0


def _powiats(only: str | None) -> list[str]:
    with session_scope() as session:
        rows = session.execute(
            text("SELECT DISTINCT left(parcel_ids[1], 4) FROM sites WHERE geom IS NOT NULL ORDER BY 1")
        ).scalars()
        found = [str(p) for p in rows if p is not None]
    return [p for p in found if only is None or p.lstrip("0") == only.lstrip("0")]


def _has_keyless(powiat: str) -> bool:
    """Whether any site of the powiat does not hold the key yet (so a rerun skips powiats that are done)."""
    with session_scope() as session:
        return bool(
            session.execute(
                text(
                    "SELECT EXISTS (SELECT 1 FROM sites WHERE left(parcel_ids[1], 4) = :powiat "
                    "AND geom IS NOT NULL AND NOT (detail -> 'features' ? 'route_corridor'))"
                ),
                {"powiat": powiat},
            ).scalar_one()
        )


def _pages(powiat: str, *, refresh: bool) -> Iterator[Sequence[Any]]:
    """Pages of (site_id, stored fact, geometry) of one powiat in `site_id` order; without `refresh` only the
    sites that do not hold the key yet."""
    keyless = "" if refresh else "AND NOT (detail -> 'features' ? 'route_corridor') "
    last = ""
    while True:
        with session_scope() as session:
            rows = session.execute(
                text(
                    "SELECT site_id, detail -> 'features' -> 'route_corridor', ST_AsBinary(geom) FROM sites "
                    "WHERE left(parcel_ids[1], 4) = :powiat AND geom IS NOT NULL AND site_id > :last "
                    + keyless
                    + "ORDER BY site_id LIMIT :n"
                ),
                {"powiat": powiat, "last": last, "n": PAGE},
            ).all()
        if not rows:
            return
        yield rows
        last = rows[-1][0]


def backfill_route(
    *, dry_run: bool = False, limit: int | None = None, powiat: str | None = None, refresh: bool = False
) -> RouteBackfillStats:
    """Store `route_corridor` on every site that does not hold it (`refresh`: on every site whose stored one
    differs). `dry_run`: count, write nothing."""
    settings, config, cfg = get_settings(), load_sources(), load_scoring()
    store = SnapshotStore(settings.raw_dir)
    zips = powiat_snapshots(store)
    spec = config.get("bdot10k")
    static = load_static_layers(settings, config, cfg, store)
    stats = RouteBackfillStats()
    for code in _powiats(powiat):
        if not refresh and not _has_keyless(code):
            continue
        started = time.monotonic()
        snapshot = _local_zip(zips.get(code))
        try:
            unit = powiat_unit(static, code)
        except ValueError:
            unit = None
        if snapshot is None or unit is None:
            log.warning("powiat %s: no PRG unit or no stored BDOT10k zip; its sites are skipped", code)
            stats.skipped_powiats += 1
            continue
        connector = Bdot10kConnector(spec, teryt=code)
        area = AreaLayers(
            forest=_layer(connector.parse_forest(snapshot).geometry, snapshot.fetched_at),
            built_up=_layer(connector.parse_built_up(snapshot).geometry, snapshot.fetched_at),
        )
        layers = build_route_layers(static, area, unit.geometry)
        del area
        stats.load_s += time.monotonic() - started
        stats.powiats += 1
        for rows in _pages(code, refresh=refresh):
            updates = []
            for site_id, stored, geom in rows:
                started = time.monotonic()
                new = fact_json(route_corridor_fact(wkb.loads(bytes(geom)), layers, static.grid, cfg.route))
                stats.compute_s += time.monotonic() - started
                stats.sites += 1
                stats.missing += new is None
                if new != stored:
                    updates.append({"site_id": site_id, "fact": json.dumps(new, ensure_ascii=False)})
            stats.written += len(updates)
            if updates and not dry_run:
                with session_scope() as session:
                    session.execute(_UPDATE, updates)
            if limit is not None and stats.written >= limit:
                return stats
        log.info("powiat %s done: %d sites so far, %.0f ms per site", code, stats.sites, stats.ms_per_site)
        del layers
        gc.collect()
    return stats


def _layer(geometry: Any, as_of: Any) -> Layer:
    return Layer(source_id="bdot10k", index=GeomIndex(geometry), as_of=as_of, confidence=Confidence.VERIFIED)
