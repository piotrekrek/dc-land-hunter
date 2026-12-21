"""OSM motorways and rivers: the crossings of the cable route proxy (C5, `route_corridor`).

The proxy (`model/features.py`, `route_corridor_fact`) counts how often a straight line from a site to the
nearest GPZ or PSE node crosses a railway (`osm_rail.py`), a motorway or a river. All three come from the
stored OSM extract, the same file the grid comes from, so a search and a backfill see the same lines:

- motorways: `highway=motorway` ways (not links, not expressways);
- rivers: `waterway=river` and `waterway=canal` ways. Streams and ditches are left out.

The shares of built-up land and forest do not come from OSM: assembling OSM areas needs a node index that does
not fit in the VPS's memory (an `osmium tags-filter` of `landuse=forest` was killed at 1.8 GB on 19.12.2026).
They come from the BDOT10k zip of the powiat (`Bdot10kConnector.parse_built_up`, `parse_forest`), which is why
a corridor that leaves the powiat is measured over its inside part only (`RouteLayers.coverage`).
Confidence is `estimated`: OSM completeness varies.
"""

from __future__ import annotations

import logging
import time
from pathlib import Path

import geopandas as gpd
import numpy as np
import osmium
import shapely

from dclh_pipeline.sources.osm_power import _NodeLocations, _power_source
from dclh_pipeline.sources.prg import EPSG

log = logging.getLogger(__name__)

SOURCE_ID = "osm_power"  # the same snapshot the grid comes from
MOTORWAY, RIVER = "motorway", "river"
LINE_FILTER = ("w/highway=motorway", "w/waterway=river,canal")


def line_kind(tags: osmium.osm.TagList) -> str | None:
    """`motorway` or `river` for a way the proxy counts as a crossing, else None."""
    if tags.get("highway") == "motorway":
        return MOTORWAY
    if tags.get("waterway") in ("river", "canal"):
        return RIVER
    return None


def read_route_lines(snapshot_path: Path) -> dict[str, gpd.GeoSeries]:
    """Motorways and rivers in EPSG:2180, one line per OSM way, keyed by `MOTORWAY` and `RIVER`."""
    path = str(_power_source(snapshot_path, LINE_FILTER, "route-lines"))
    started = time.monotonic()
    refs: list[np.ndarray] = []
    kinds: list[str] = []
    ways = osmium.FileProcessor(path, osmium.osm.WAY).with_filter(
        osmium.filter.KeyFilter("highway", "waterway")
    )
    for way in ways:
        if not isinstance(way, osmium.osm.Way):
            continue
        kind = line_kind(way.tags)
        nodes = np.fromiter((n.ref for n in way.nodes), dtype=np.int64)
        if kind is not None and len(nodes) >= 2:
            refs.append(nodes)
            kinds.append(kind)
    locations = _NodeLocations.read(path, np.concatenate(refs) if refs else None)
    out: dict[str, list[shapely.Geometry]] = {MOTORWAY: [], RIVER: []}
    for kind, way_refs in zip(kinds, refs, strict=True):
        geom = locations.way_geometry(way_refs, "line")
        if geom is not None:  # None: cut off at the extract's border
            out[kind].append(geom)
    series = {
        kind: gpd.GeoSeries(geoms, crs="EPSG:4326").to_crs(f"EPSG:{EPSG}") for kind, geoms in out.items()
    }
    log.info(
        "OSM route lines: %d motorway and %d river ways in %.0f s",
        len(series[MOTORWAY]),
        len(series[RIVER]),
        time.monotonic() - started,
    )
    return series
