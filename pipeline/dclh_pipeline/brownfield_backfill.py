"""Recompute the `powered_brownfield` fact on every stored site by today's rule (no new search).

The rule changed on 21.12.2026 (docs/SCORING.md): the site must lie on the industrial area, and utilities do
not count as a plant's own station. Only that key of `detail.features` is written, on the sites whose stored
value (true, false or missing) differs, so a rerun writes nothing. The fact feeds the score bonus and the
built-up rule of the profiles, so run `dclh rescore-all --write` and `dclh reprofile` after it. Rewriting
`detail` copies its TOASTed JSON, so a large run goes in batches (`limit`) with a vacuum of `sites` between
them (docs/RUNBOOK.md). The next search of a powiat computes the same value anyway.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from shapely import wkb
from sqlalchemy import text

from dclh_pipeline.config import load_scoring, load_sources
from dclh_pipeline.db import session_scope
from dclh_pipeline.layers import load_static_layers
from dclh_pipeline.model.features import GridIndex, Layer, powered_brownfield
from dclh_pipeline.scoring.rating import to_jsonable
from dclh_pipeline.settings import get_settings
from dclh_pipeline.snapshots import SnapshotStore
from dclh_pipeline.sources.osm_industrial import industrial_layer, read_industrial

PAGE = 2000  # sites per page and transaction

_UPDATE = text(
    """
    UPDATE sites SET detail = jsonb_set(detail, '{features,powered_brownfield}', CAST(:fact AS jsonb))
    WHERE site_id = :site_id
    """
)


@dataclass
class BackfillStats:
    sites: int = 0
    written: int = 0  # sites whose stored value differs (the only ones written)
    was_true: int = 0
    now_true: int = 0


def load_layers() -> tuple[Layer | None, GridIndex]:
    """The industrial areas of the whole extract and the grid, as a search builds them."""
    settings = get_settings()
    store = SnapshotStore(settings.raw_dir)
    static = load_static_layers(settings, load_sources(), load_scoring(), store)
    industrial = industrial_layer(read_industrial(static.osm_snapshot.path), static.osm_snapshot.fetched_at)
    if industrial is None:
        raise ValueError("the OSM industrial layer could not be read (is osmium-tool installed?)")
    return industrial, static.grid


def _value(fact: object) -> object:
    return fact.get("value") if isinstance(fact, dict) else None


def backfill_brownfield(*, dry_run: bool, limit: int | None = None) -> BackfillStats:
    """Store the recomputed fact on every site whose stored one differs.

    `dry_run`: count, write nothing. `limit`: stop after the page where this many sites were written.
    """
    industrial, grid = load_layers()
    stats, last = BackfillStats(), ""
    while True:
        with session_scope() as session:
            rows = session.execute(
                text(
                    "SELECT site_id, detail -> 'features' -> 'powered_brownfield', ST_AsBinary(geom) "
                    "FROM sites WHERE site_id > :last ORDER BY site_id LIMIT :n"
                ),
                {"last": last, "n": PAGE},
            ).all()
            updates = []
            for site_id, old, geom in rows:
                new = to_jsonable(powered_brownfield(wkb.loads(bytes(geom)), industrial, grid))
                stats.sites += 1
                stats.was_true += _value(old) is True
                stats.now_true += _value(new) is True
                if _value(old) != _value(new):  # a newer `as_of` alone is not worth rewriting `detail`
                    stats.written += 1
                    updates.append({"site_id": site_id, "fact": json.dumps(new, ensure_ascii=False)})
            if updates and not dry_run:
                session.execute(_UPDATE, updates)
        if not rows or (limit is not None and stats.written >= limit):
            break
        last = rows[-1][0]
    return stats
