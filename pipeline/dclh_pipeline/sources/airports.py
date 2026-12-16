"""Passenger airports with scheduled traffic, from `connectivity.airports` in config/scoring.yaml.

Not a fetched source: the list is short and changes rarely, and OSM's aerodromes include farm strips and
gliding fields. The points are the OSM airport area centres (checked on `airports_as_of`), so the distance
is an estimate of a few km either way, never a travel time. Information only: no score uses it.
"""

from __future__ import annotations

from datetime import UTC, datetime, time

from pyproj import Transformer
from shapely.geometry import Point

from dclh_pipeline.config import ConnectivityParams
from dclh_pipeline.model.features import GeomIndex, Layer
from dclh_pipeline.model.provenance import Confidence

SOURCE_ID = "airports"
_to_2180 = Transformer.from_crs(4326, 2180, always_xy=True)


def airport_layer(cfg: ConnectivityParams) -> Layer | None:
    """The configured airports as EPSG:2180 points, each labelled `Katowice (KTW)`. None for an empty list."""
    if not cfg.airports:
        return None
    points = [Point(_to_2180.transform(a.lon, a.lat)) for a in cfg.airports]
    as_of = None if cfg.airports_as_of is None else datetime.combine(cfg.airports_as_of, time(), UTC)
    return Layer(
        source_id=SOURCE_ID,
        index=GeomIndex(points),
        as_of=as_of,
        confidence=Confidence.ESTIMATED,
        attrs=tuple({"label": f"{a.name} ({a.iata})"} for a in cfg.airports),
    )
