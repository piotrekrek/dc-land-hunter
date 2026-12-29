"""Recount the 110 kV lines near every stored site by today's rule (no new search).

Since 30.10.2026 the N-1 count means physical lines, not OSM ways (docs/SCORING.md), but only a new search of
the powiat wrote it. A site last searched before that kept the way count.

Only `independent_110_lines_near` in `detail.features` is written, on the sites whose stored number differs,
so a rerun writes nothing. The count feeds the N-1 points and their text on the card: run `dclh rescore-all
--write` after it. Rewriting `detail` copies its TOASTed JSON, so a large run goes in batches (`limit`) with
a vacuum of `sites` between them (docs/RUNBOOK.md). The 60 MW tier of small plots (`sites.grid60`) is not
redone here: their next search does it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from shapely.geometry.base import BaseGeometry

from dclh_pipeline.backfill import fact_json, merge_facts
from dclh_pipeline.config import load_scoring, load_sources
from dclh_pipeline.layers import load_static_layers
from dclh_pipeline.model.features import GridIndex, independent_lines_fact
from dclh_pipeline.settings import get_settings
from dclh_pipeline.snapshots import SnapshotStore

KEY = "independent_110_lines_near"
N1_MIN = 2  # from this many lines a site gets the N-1 points (`grid_n1` in scoring/engine.py)


@dataclass
class LineStats:
    sites: int = 0
    written: int = 0  # sites whose stored count differs (the only ones written)
    max_before: int = 0
    max_after: int = 0
    lost_n1: int = 0  # 2 or more lines before, fewer now
    gained_n1: int = 0


def load_grid() -> GridIndex:
    """The grid of the current OSM extract, as a search builds it."""
    settings = get_settings()
    static = load_static_layers(settings, load_sources(), load_scoring(), SnapshotStore(settings.raw_dir))
    if not len(static.grid.line110):
        raise ValueError("no 110 kV line in the OSM extract: refusing to blank the stored counts")
    return static.grid


def backfill_lines(*, dry_run: bool, limit: int | None = None) -> LineStats:
    """Store the recounted lines on every site whose stored number differs.

    `dry_run`: count, write nothing. `limit`: stop after the page where this many sites were written.
    """
    grid, cfg, stats = load_grid(), load_scoring(), LineStats()

    def patch(stored: dict[str, Any], geom: BaseGeometry) -> dict[str, Any]:
        new = fact_json(independent_lines_fact(geom, grid, cfg))
        before, after = (stored.get(KEY) or {}).get("value"), new["value"]
        stats.max_before = max(stats.max_before, before or 0)
        stats.max_after = max(stats.max_after, after)
        stats.lost_n1 += (before or 0) >= N1_MIN > after
        stats.gained_n1 += (before or 0) < N1_MIN <= after
        # A newer `as_of` alone is not worth rewriting `detail`.
        return {KEY: new} if before != after else {}

    merged = merge_facts(patch, dry_run=dry_run, limit=limit)
    stats.sites, stats.written = merged.sites, merged.written
    return stats
