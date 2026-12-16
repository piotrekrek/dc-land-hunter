"""Railway lines from the stored OSM extract: the distance to the nearest one (TAK question 1.24, 16.12.2026).

TAK Partners ask for the distance in km from each site to railway lines and dangerous-goods routes, as a risk
item. It is context only: no points (owner, 16.12.2026).

Source: the `osm_power` snapshot (the Geofabrik Poland extract), not BDOT10k. BDOT10k (`OT_SKTR_L`) is the
official track layer, but it comes one powiat zip at a time and only for powiats a search has reached, so a
line just across the powiat border would be missed and the stored sites could not be backfilled without
downloading hundreds of zips. The OSM extract covers the whole country in one file that is already on disk.

A railway line here is a way tagged `railway=rail` (OSM's tag for a track in use: abandoned, disused, tram,
light rail, narrow gauge, preserved and planned lines carry other values). Two kinds are left out:

- `service=*`: sidings, yards, spurs and crossovers. They belong to a station or a plant, not to a line.
- `usage=tourism`: heritage lines that carry no freight.

Confidence is `estimated`: whether a line is in use is only as current as its OSM tags.
"""

from __future__ import annotations

import logging
import time
from datetime import datetime
from pathlib import Path

import geopandas as gpd
import numpy as np
import osmium

from dclh_pipeline.model.features import GeomIndex, Layer
from dclh_pipeline.model.provenance import Confidence
from dclh_pipeline.sources.osm_power import _NodeLocations, _power_source
from dclh_pipeline.sources.prg import EPSG

log = logging.getLogger(__name__)

RAIL_FILTER = ("w/railway=rail",)
SOURCE_ID = "osm_power"  # the same snapshot the grid comes from


def is_line(tags: osmium.osm.TagList) -> bool:
    """A railway line in use: `railway=rail`, not a service track, not a heritage line."""
    return tags.get("railway") == "rail" and "service" not in tags and tags.get("usage") != "tourism"


def read_rail(snapshot_path: Path) -> gpd.GeoSeries:
    """Railway lines in EPSG:2180, one line per OSM way."""
    path = str(_power_source(snapshot_path, RAIL_FILTER, "rail"))
    started = time.monotonic()
    refs: list[np.ndarray] = []
    for way in osmium.FileProcessor(path, osmium.osm.WAY).with_filter(osmium.filter.KeyFilter("railway")):
        if not isinstance(way, osmium.osm.Way) or not is_line(way.tags):
            continue
        nodes = np.fromiter((n.ref for n in way.nodes), dtype=np.int64)
        if len(nodes) >= 2:
            refs.append(nodes)
    locations = _NodeLocations.read(path, np.concatenate(refs) if refs else None)
    geoms = [g for g in (locations.way_geometry(r, "line") for r in refs) if g is not None]  # None: cut off
    lines = gpd.GeoSeries(geoms, crs="EPSG:4326").to_crs(f"EPSG:{EPSG}")
    log.info(
        "OSM rail: %d line ways, %.0f km, in %.0f s",
        len(lines),
        lines.length.sum() / 1000,
        time.monotonic() - started,
    )
    return lines


def rail_layer(lines: gpd.GeoSeries, as_of: datetime | None) -> Layer | None:
    """The railway lines as a layer; `None` when the extract has none (so the distance stays missing)."""
    if lines.empty:
        return None
    return Layer(source_id=SOURCE_ID, index=GeomIndex(lines), as_of=as_of, confidence=Confidence.ESTIMATED)
