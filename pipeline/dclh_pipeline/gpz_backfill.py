"""Say on every stored site which GPZ its published MW belongs to, without a new search.

Searches store `published_gpz` since 30.12.2026. This fills it on older sites from the saved DSO lists and the
saved OSM extract. It never changes the MW, so the score and the verdicts stay as they are.

A stored MW is compared with the edition of the list it was read from (operator and date), not with the
newest one: the lists are refreshed monthly, the sites only when they are searched. Only a site whose stored
MW can be shown to be a station's gets the name (`agree`): the nearest station of that edition has the same
MW, and no other station of that operator with the same MW is within reach. Everything else is counted and
left alone until its next search:
- `no_edition`: the edition the MW came from is not among the saved lists.
- `mw_differs`: in that edition the nearest station has another MW or operator (the map changed since).
- `undecided`: another station within reach publishes the same MW (a shared group value, or a common 0), so
  the stored number does not say which of them it was read from.

Rewriting `detail` copies its TOASTed JSON, so a large run goes in batches (`limit`) with a vacuum of `sites`
between them (docs/RUNBOOK.md).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Any

from shapely.geometry.base import BaseGeometry

from dclh_pipeline.backfill import changed, fact_json, merge_facts
from dclh_pipeline.config import ScoringConfig, load_scoring, load_sources
from dclh_pipeline.grid_capacity import DSO_SOURCES, load_grid_capacity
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
from dclh_pipeline.scoring.rating import to_jsonable
from dclh_pipeline.settings import get_settings
from dclh_pipeline.snapshots import SnapshotStore, ensure_local
from dclh_pipeline.sources.osm_power import OsmPowerConnector, to_grid

# (operator, publication date as stored on a site) -> the capacities when that edition was the one in use
Editions = Mapping[tuple[str, str], GpzCapacityLayer]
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
    no_edition: int = 0  # the list the stored MW came from was not kept: left alone
    mw_differs: int = 0  # the nearest station of that edition has another MW or operator: left alone


def load_layers() -> tuple[GridIndex, Editions]:
    """The grid of a search today, and the published capacities per saved edition of each operator's list."""
    settings, config, cfg = get_settings(), load_sources(), load_scoring()
    store = SnapshotStore(settings.raw_dir)
    static = load_static_layers(settings, config, cfg, store)
    osm = OsmPowerConnector(config.get("osm_power")).parse(static.osm_snapshot)
    substations, _ = to_grid(osm)
    editions: dict[tuple[str, str], GpzCapacityLayer] = {}
    for source_id in DSO_SOURCES:
        # The same file fetched on another day is another edition: Tauron prints no date, so the day counts.
        good = {(s.sha256, s.fetched_at.date()): s for s in store.history(source_id) if s.good}
        for snapshot in good.values():
            local = replace(snapshot, path=ensure_local(snapshot.path))
            layer = load_grid_capacity(store, config, substations, cfg, editions={source_id: local}).capacity
            for item in layer.items if layer else ():  # a file typed in by hand can hold several dates
                if layer and item.source_id == source_id:
                    editions[source_id, to_jsonable(item.as_of)] = layer
    if not editions:
        raise ValueError("no saved DSO capacity list: nothing to fill")
    return static.grid, editions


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
    (grid, editions), cfg, stats = load_layers(), load_scoring(), GpzStats()

    def patch(stored: dict[str, Any], geom: BaseGeometry) -> dict[str, Any]:
        held = stored.get(MW) or {}
        if held.get("value") is None:
            return {}
        stats.with_mw += 1
        stats.zero += held["value"] == 0
        layer = editions.get((held.get("source_id", ""), held.get("as_of", "")))
        if layer is None:
            stats.no_edition += 1
            return {}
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
