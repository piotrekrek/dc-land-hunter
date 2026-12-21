"""Information on PSE 220/400 kV stations: wind and PV capacity nearby and the owner's notes (PLAN.md R4).

Wind and PV MW come from the OSM RES layer (`sources/osm_res.py`): the capacity of every object whose
representative point lies within `stations.res_km` of the station. Objects under `MIN_OBJECT_MW` (rooftop PV)
are dropped, as for clusters. A plant outline and the generators inside it describe the same capacity, so per
source the larger of the two sums counts. OSM maps only part of the installed capacity: the numbers are
estimates, informational, never a rule or a ranking key. `dclh backfill-station-res` stores them in
`station_res`; the API only reads them.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import geopandas as gpd
import numpy as np
import pandas as pd
from sqlalchemy import text
from sqlalchemy.orm import Session

from dclh_pipeline.sources.osm_res import MIN_OBJECT_MW, SOLAR, WIND


@dataclass(frozen=True)
class StationRes:
    station_id: int
    wind_mw: float
    solar_mw: float
    wind_objects: int
    solar_objects: int


def station_res(objects: gpd.GeoDataFrame, stations: gpd.GeoDataFrame, radius_km: float) -> list[StationRes]:
    """Wind and PV MW within `radius_km` of each station (`osm_id` and a point in EPSG:2180)."""
    kept = objects[objects["mw"] >= MIN_OBJECT_MW]
    points = np.column_stack(
        [kept.geometry.representative_point().x.to_numpy(), kept.geometry.representative_point().y.to_numpy()]
    )
    out: list[StationRes] = []
    for osm_id, geom in zip(stations["osm_id"], stations.geometry, strict=True):
        near = np.hypot(points[:, 0] - geom.x, points[:, 1] - geom.y) <= radius_km * 1000.0
        group = kept[near]
        totals: dict[str, tuple[float, int]] = {}
        for source in (WIND, SOLAR):
            part = group[group["source"] == source]
            by_power = part.groupby("power")["mw"].sum()
            totals[source] = (
                float(max(by_power.get("generator", 0.0), by_power.get("plant", 0.0))),
                len(part),
            )
        out.append(
            StationRes(int(osm_id), totals[WIND][0], totals[SOLAR][0], totals[WIND][1], totals[SOLAR][1])
        )
    return out


def load_nodes(session: Session) -> gpd.GeoDataFrame:
    """The PSE 220/400 kV stations of the database (class `operator_gpz`, as `stations.py` counts them)."""
    rows = session.execute(
        text(
            "SELECT osm_id, ST_X(geom) AS x, ST_Y(geom) AS y FROM substations "
            "WHERE cls = 'NODE_220_400' AND station_class = 'operator_gpz' ORDER BY osm_id"
        )
    ).all()
    frame = pd.DataFrame(rows, columns=["osm_id", "x", "y"])
    return gpd.GeoDataFrame(
        frame[["osm_id"]], geometry=gpd.points_from_xy(frame["x"], frame["y"]), crs="EPSG:2180"
    )


def store_station_res(
    session: Session, rows: list[StationRes], *, radius_km: float, as_of: datetime | None
) -> None:
    """Replace the table: a station gone from the grid leaves no stale row."""
    session.execute(text("DELETE FROM station_res"))
    if rows:
        session.execute(
            text(
                "INSERT INTO station_res (station_id, wind_mw, solar_mw, wind_objects, solar_objects, "
                "radius_km, as_of) VALUES (:station_id, :wind_mw, :solar_mw, :wind_objects, "
                ":solar_objects, :radius_km, :as_of)"
            ),
            [{**r.__dict__, "radius_km": radius_km, "as_of": as_of} for r in rows],
        )


def store_station_notes(session: Session, notes: pd.DataFrame) -> None:
    """Replace the table with the imported file (the owner's table is the whole truth)."""
    session.execute(text("DELETE FROM station_notes"))
    records = [
        {
            "station_id": r["osm_id"],
            "name": r["name"],
            "year": r["modernised_year"],
            "sections": r["sections"],
            "note": r["note"],
            "day": r["date"],
            "source": r["source"],
        }
        for r in notes.astype(object).where(notes.notna(), None).to_dict("records")
    ]
    if records:
        session.execute(
            text(
                "INSERT INTO station_notes "
                "(station_id, name, modernised_year, sections, note, noted_on, source) "
                "VALUES (:station_id, :name, :year, :sections, :note, :day, :source)"
            ),
            records,
        )
