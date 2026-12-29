"""Say on every stored site which GPZ its published MW belongs to, without a new search.

Searches store `published_gpz` since 30.12.2026. This fills it on older sites from the saved DSO lists and the
saved OSM extract. It never changes the MW: a site whose MW, operator or publication date would come out
different today is counted (`mw_differs`) and left alone. Nothing then proves that the stored MW is this
station's, and a new MW also needs `rescore-all`; its next search settles it. So the
score and the verdicts stay as they are. Rewriting `detail` copies its TOASTed JSON, so a large run goes in
batches (`limit`) with a vacuum of `sites` between them (docs/RUNBOOK.md).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from shapely.geometry.base import BaseGeometry

from dclh_pipeline.backfill import changed, fact_json, merge_facts
from dclh_pipeline.config import load_scoring, load_sources
from dclh_pipeline.layers import load_static_layers
from dclh_pipeline.model.features import (
    GpzCapacityLayer,
    GridIndex,
    published_gpz_fact,
    published_headroom_fact,
)
from dclh_pipeline.settings import get_settings
from dclh_pipeline.snapshots import SnapshotStore

MW, STATION = "published_gpz_headroom_mw", "published_gpz"


@dataclass
class GpzStats:
    sites: int = 0
    written: int = 0
    with_mw: int = 0  # sites that hold a published MW
    nearer: int = 0  # of these, sites with a nearer GPZ without data
    mw_differs: int = 0  # today's MW, operator or publication is not the stored one: left alone


def load_layers() -> tuple[GridIndex, GpzCapacityLayer]:
    """The grid and the published capacities as a search builds them today."""
    settings = get_settings()
    static = load_static_layers(settings, load_sources(), load_scoring(), SnapshotStore(settings.raw_dir))
    if static.capacity.capacity is None or not static.capacity.capacity.items:
        raise ValueError("no saved DSO capacity list: nothing to fill")
    return static.grid, static.capacity.capacity


def backfill_gpz(*, dry_run: bool, limit: int | None = None) -> GpzStats:
    (grid, layer), cfg, stats = load_layers(), load_scoring(), GpzStats()

    def patch(stored: dict[str, Any], geom: BaseGeometry) -> dict[str, Any]:
        held = stored.get(MW) or {}
        stats.with_mw += held.get("value") is not None
        fact = published_headroom_fact(geom, layer, cfg)
        now = fact_json(fact) if fact is not None else {}
        if any(now.get(k) != held.get(k) for k in ("value", "source_id", "as_of")):
            stats.mw_differs += 1
            return {}
        station = published_gpz_fact(geom, layer, grid, cfg)
        if station is None:
            return {}
        stats.nearer += station.value["nearer"] is not None
        return changed(stored, {STATION: fact_json(station)})

    merged = merge_facts(patch, dry_run=dry_run, limit=limit)
    stats.sites, stats.written = merged.sites, merged.written
    return stats
