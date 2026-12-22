"""Fill `dist_airport_km` and `airport_name` on every stored site (TAK question 1.26).

The facts score nothing, so only they change; see `backfill.py` for the shared loop.
"""

from __future__ import annotations

from typing import Any

from shapely.geometry.base import BaseGeometry

from dclh_pipeline.backfill import BackfillStats, changed, merge_facts
from dclh_pipeline.config import load_scoring
from dclh_pipeline.model.features import Layer, airport_facts
from dclh_pipeline.scoring.rating import to_jsonable
from dclh_pipeline.sources.airports import airport_layer


def airport_patch(stored_features: dict[str, Any] | None, geom: BaseGeometry, layer: Layer) -> dict[str, Any]:
    """The airport facts of one site as stored JSON, or {} when the stored ones are already these."""
    return changed(stored_features or {}, to_jsonable(airport_facts(geom, layer)))


def backfill_airports(*, dry_run: bool, limit: int | None = None) -> BackfillStats:
    """Raises when `connectivity.airports` is empty, so a missing list never wipes stored distances."""
    layer = airport_layer(load_scoring().connectivity)
    if layer is None:
        raise ValueError("connectivity.airports in config/scoring.yaml is empty")
    return merge_facts(lambda stored, geom: airport_patch(stored, geom, layer), dry_run=dry_run, limit=limit)
