"""Say on every stored site which GPZ its published MW belongs to, without a new search.

Searches store `published_gpz` since 30.12.2026. This fills it on older sites from the saved DSO lists and the
saved OSM extract. It never changes the MW, so the score and the verdicts stay as they are.

Only a site whose stored MW can be shown to be today's station's gets the name (`agree`): same MW, operator
and publication date, and no other station of that operator with the same MW within reach. Everything else is
counted and left alone until its next search:
- `mw_differs`: today's MW, operator or publication date is not the stored one. A new MW also needs
  `rescore-all`.
- `undecided`: another station within reach publishes the same MW (a shared group value, or a common 0), so
  the stored number does not say which of them it was read from.

Rewriting `detail` copies its TOASTed JSON, so a large run goes in batches (`limit`) with a vacuum of `sites`
between them (docs/RUNBOOK.md).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from shapely.geometry.base import BaseGeometry

from dclh_pipeline.backfill import changed, fact_json, merge_facts
from dclh_pipeline.config import ScoringConfig, load_scoring, load_sources
from dclh_pipeline.layers import load_static_layers
from dclh_pipeline.model.features import (
    M_PER_KM,
    GpzCapacityItem,
    GpzCapacityLayer,
    GridIndex,
    nearest_published_gpz,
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
    zero: int = 0  # of these, a published 0 MW (a real value, not a gap)
    agree: int = 0  # the station is certain
    undecided: int = 0  # another station within reach has the same MW: left alone
    undecided_group: int = 0  # of these, all such stations share one group value
    nearer: int = 0  # of `agree`, sites with a nearer GPZ without data
    mw_differs: int = 0  # today's MW, operator or publication is not the stored one: left alone


def load_layers() -> tuple[GridIndex, GpzCapacityLayer]:
    """The grid and the published capacities as a search builds them today."""
    settings = get_settings()
    static = load_static_layers(settings, load_sources(), load_scoring(), SnapshotStore(settings.raw_dir))
    if static.capacity.capacity is None or not static.capacity.capacity.items:
        raise ValueError("no saved DSO capacity list: nothing to fill")
    return static.grid, static.capacity.capacity


def same_mw_nearby(site: BaseGeometry, layer: GpzCapacityLayer, cfg: ScoringConfig) -> list[GpzCapacityItem]:
    """The other stations within reach that publish the MW of the nearest one, for the same operator."""
    nearest = nearest_published_gpz(site, layer, cfg)
    if nearest is None:
        return []
    near = [layer.items[i] for i in layer.index.indices_within_m(site, cfg.grid.published_gpz_km * M_PER_KM)]
    return [
        i
        for i in near
        if (i.mw, i.source_id) == (nearest.mw, nearest.source_id) and i.gpz_name != nearest.gpz_name
    ]


def backfill_gpz(*, dry_run: bool, limit: int | None = None) -> GpzStats:
    (grid, layer), cfg, stats = load_layers(), load_scoring(), GpzStats()

    def patch(stored: dict[str, Any], geom: BaseGeometry) -> dict[str, Any]:
        held = stored.get(MW) or {}
        stats.with_mw += held.get("value") is not None
        stats.zero += held.get("value") == 0
        fact = published_headroom_fact(geom, layer, cfg)
        now = fact_json(fact) if fact is not None else {}
        if any(now.get(k) != held.get(k) for k in ("value", "source_id", "as_of")):
            stats.mw_differs += 1
            return {}
        station = published_gpz_fact(geom, layer, grid, cfg)
        if station is None:
            return {}
        if others := same_mw_nearby(geom, layer, cfg):
            stats.undecided += 1
            group = station.value["group"]
            stats.undecided_group += bool(group) and all(o.group == group for o in others)
            return {}
        stats.agree += 1
        stats.nearer += station.value["nearer"] is not None
        return changed(stored, {STATION: fact_json(station)})

    merged = merge_facts(patch, dry_run=dry_run, limit=limit)
    stats.sites, stats.written = merged.sites, merged.written
    return stats
