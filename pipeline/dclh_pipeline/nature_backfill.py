"""Fill the GDOŚ nearest-area distances (TAK question 4.4) on every stored site from its geometry.

No new search. The distances are informational and never scored, so only those four keys of
`detail.features` change: the score, profiles and `site_history` stay as they are. A site that already holds
the same values is skipped, so a rerun writes nothing. Rewriting `detail` copies its TOASTed JSON, so a large
run goes in batches (`limit`) with a vacuum of `sites` between them (docs/RUNBOOK.md). The next search of a
powiat computes them anyway.
"""

from __future__ import annotations

from typing import Any

from shapely.geometry.base import BaseGeometry

from dclh_pipeline.backfill import BackfillStats, changed, merge_facts
from dclh_pipeline.config import load_sources
from dclh_pipeline.model.features import NatureDistanceLayer, nature_distance_facts
from dclh_pipeline.scoring.rating import to_jsonable
from dclh_pipeline.settings import get_settings
from dclh_pipeline.snapshots import SnapshotStore
from dclh_pipeline.sources.gdos import NATURE_DISTANCE_KINDS, GdosConnector, nature_distance_layer
from dclh_pipeline.sources.prg import PrgConnector


def load_nature_layer() -> NatureDistanceLayer:
    """The GDOŚ areas and Poland's outline from the latest `gdos` and `prg` snapshots."""
    store, config = SnapshotStore(get_settings().raw_dir), load_sources()
    gdos_snapshot, prg_snapshot = store.current("gdos"), store.current("prg")
    if gdos_snapshot is None or prg_snapshot is None:
        raise ValueError("no saved gdos or prg snapshot; run `dclh fetch gdos` and `dclh fetch prg` first")
    gdos = GdosConnector(config.get("gdos")).parse(gdos_snapshot)
    admin = PrgConnector(config.get("prg")).parse(prg_snapshot)
    return nature_distance_layer(gdos, admin[admin["level"] == "country"].geometry, gdos_snapshot.fetched_at)


def site_nature_json(geom: BaseGeometry, layer: NatureDistanceLayer) -> dict[str, Any]:
    """The four stored keys of one site, as a search would store them (null when missing)."""
    facts = nature_distance_facts(geom, layer)
    return {name: to_jsonable(facts.get(name)) for name in NATURE_DISTANCE_KINDS}


def backfill_nature(*, dry_run: bool, limit: int | None = None) -> BackfillStats:
    """Store the distances on every site whose stored ones differ.

    `dry_run`: count, write nothing. `limit`: stop after the page where this many sites were written, so the
    run can go in batches with a vacuum between them (a rerun skips the sites already written).
    """
    layer = load_nature_layer()
    missing = 0

    def patch(stored: dict[str, Any], geom: BaseGeometry) -> dict[str, Any]:
        nonlocal missing
        new = site_nature_json(geom, layer)
        missing += sum(v is None for v in new.values())
        return changed(stored, new)

    stats = merge_facts(patch, dry_run=dry_run, limit=limit)
    stats.missing = missing  # distances left missing: no area, or one may lie abroad
    return stats
