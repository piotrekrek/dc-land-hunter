"""Recompute the `powered_brownfield` fact on every stored site by today's rule (no new search).

The rule changed on 21.12.2026 (docs/SCORING.md): the site must lie on the industrial area, and utilities do
not count as a plant's own station. Only that key of `detail.features` is written, on the sites whose stored
value (true, false or missing) differs, so a rerun writes nothing. The fact feeds the score bonus and the
built-up rule of the profiles, so run `dclh rescore-all --write` after it. Rewriting
`detail` copies its TOASTed JSON, so a large run goes in batches (`limit`) with a vacuum of `sites` between
them (docs/RUNBOOK.md). The next search of a powiat computes the same value anyway.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from shapely.geometry.base import BaseGeometry

from dclh_pipeline.backfill import merge_facts
from dclh_pipeline.config import load_scoring, load_sources
from dclh_pipeline.layers import load_static_layers
from dclh_pipeline.model.features import GridIndex, Layer, powered_brownfield
from dclh_pipeline.scoring.rating import to_jsonable
from dclh_pipeline.settings import get_settings
from dclh_pipeline.snapshots import SnapshotStore
from dclh_pipeline.sources.osm_industrial import industrial_layer, read_industrial


@dataclass
class BrownfieldStats:
    sites: int
    written: int  # sites whose stored value differs (the only ones written)
    was_true: int
    now_true: int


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


def backfill_brownfield(*, dry_run: bool, limit: int | None = None) -> BrownfieldStats:
    """Store the recomputed fact on every site whose stored one differs.

    `dry_run`: count, write nothing. `limit`: stop after the page where this many sites were written.
    """
    industrial, grid = load_layers()
    was_true = now_true = 0

    def patch(stored: dict[str, Any], geom: BaseGeometry) -> dict[str, Any]:
        nonlocal was_true, now_true
        old = _value(stored.get("powered_brownfield"))
        new = to_jsonable(powered_brownfield(geom, industrial, grid))
        was_true += old is True
        now_true += _value(new) is True
        # A newer `as_of` alone is not worth rewriting `detail`.
        return {"powered_brownfield": new} if old != _value(new) else {}

    stats = merge_facts(patch, dry_run=dry_run, limit=limit)
    return BrownfieldStats(stats.sites, stats.written, was_true, now_true)
