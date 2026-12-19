"""Stations of the "PSE 100+" beta view (PLAN.md E2): one row per PSE 220/400 kV station, with its sites.

A site belongs to its nearest station (`sites.node_osm_id`, migration 0024), and counts when it lies within
`max_km` of it, is not excluded and has `min_mw` or more of estimated land capacity. "Two independent lines"
means two independent stations (owner, 19.12.2026): a site has a second station when `node2_km` (0026) is
within `max_km` too. The rules come from `pse100` in `config/scoring.yaml`; the web page, the API and the MCP
tool all read this module, so they agree. The default profile is `pse100`, whose verdict holds the same
two-station rule.

Lines entering a station come from OSM (`lines`): their number is information, an estimate, never a rule or a
ranking key.
"""

from __future__ import annotations

from typing import Any, Literal

from sqlalchemy import text
from sqlalchemy.orm import Session

from dclh_pipeline.config import Pse100, load_scoring

Profile = Literal["built", "container", "pse100"]
VERDICTS = ("green", "yellow", "red", "manual")
CAPACITY_NOTE = "brak danych o mocy (PSE nie publikuje dla odbiorów)"

# A site is in range of its station within `max_km` (outline to the station point, EPSG:2180).
# `profile` is a Literal, so the column name never comes from the query string.
_IN_RANGE = """
    SELECT s.node_osm_id AS station_id, s.site_id, s.score, s.area_ha, s.estimated_mw,
           s.verdict_{profile} AS verdict, ST_Distance(s.geom, n.geom) / 1000.0 AS dist_km,
           s.verdict_{profile} IS DISTINCT FROM 'red' AS qualifying,
           s.node2_km AS second_km, s.node2_osm_id AS second_id, n2.name AS second_name,
           coalesce(s.node2_km <= :max_km, false) AS two_stations,
           ST_X(ST_Transform(ST_PointOnSurface(s.geom), 4326)) AS lon,
           ST_Y(ST_Transform(ST_PointOnSurface(s.geom), 4326)) AS lat
    FROM sites s
    JOIN substations n ON n.osm_id = s.node_osm_id
    LEFT JOIN substations n2 ON n2.osm_id = s.node2_osm_id
    WHERE s.kind = 'standard' AND NOT s.excluded AND s.estimated_mw >= :min_mw
      AND n.cls = 'NODE_220_400' AND n.station_class = ANY(:classes)
      AND ST_DWithin(s.geom, n.geom, :max_m){station}
"""


def _params(rules: Pse100, max_km: float, min_mw: float) -> dict[str, Any]:
    return {
        "min_mw": min_mw,
        "max_m": max_km * 1000.0,
        "max_km": max_km,
        "classes": list(rules.station_classes),
    }


def _in_range(profile: Profile, station: bool = False) -> str:
    return _IN_RANGE.format(profile=profile, station=" AND n.osm_id = :station_id" if station else "")


_STATIONS = """
    SELECT r.station_id, n.name, n.operator, n.voltages,
           ST_X(ST_Transform(n.geom, 4326)) AS lon, ST_Y(ST_Transform(n.geom, 4326)) AS lat,
           count(*) AS sites, count(*) FILTER (WHERE r.verdict = 'green') AS green,
           count(*) FILTER (WHERE r.verdict = 'yellow') AS yellow,
           count(*) FILTER (WHERE r.verdict = 'red') AS red,
           count(*) FILTER (WHERE r.verdict IS NULL OR r.verdict NOT IN ('green', 'yellow', 'red')) AS manual,
           count(*) FILTER (WHERE r.two_stations) AS two_station_sites,
           coalesce(sum(r.area_ha) FILTER (WHERE r.two_stations), 0) AS two_station_ha,
           count(*) FILTER (WHERE r.qualifying) AS qualifying_sites,
           coalesce(sum(r.area_ha) FILTER (WHERE r.qualifying), 0) AS qualifying_ha,
           min(r.dist_km) FILTER (WHERE r.qualifying) AS nearest_km,
           max(r.score) FILTER (WHERE r.qualifying) AS best_score
    FROM ({in_range}) r JOIN substations n ON n.osm_id = r.station_id
    GROUP BY r.station_id, n.name, n.operator, n.voltages, n.geom
"""

# 220/400 kV lines (ways) with an end at the station. A line that passes through is two ways, so it
# counts twice, which is right: two lines enter the station.
_LINES = text(
    """
    SELECT n.osm_id AS station_id, count(l.osm_id) AS lines,
           coalesce(sum(greatest(coalesce(l.circuits, 1), 1)), 0) AS circuits
    FROM substations n
    LEFT JOIN lines l ON l.voltage >= :min_v
         AND (ST_DWithin(ST_StartPoint(l.geom), n.geom, :end_m)
              OR ST_DWithin(ST_EndPoint(l.geom), n.geom, :end_m))
    WHERE n.osm_id = ANY(:ids)
    GROUP BY n.osm_id
    """
)

# Wind and PV capacity near a station (`dclh backfill-station-res`) and the owner's notes (`dclh import-manual
# pse_station_notes`): information on the row, never a rule or a ranking key (PLAN.md R4).
_RES = text(
    """
    SELECT station_id, wind_mw, solar_mw, wind_objects, solar_objects, radius_km, source_id, as_of, confidence
    FROM station_res WHERE station_id = ANY(:ids)
    """
)
_NOTES = text(
    """
    SELECT station_id, modernised_year, sections, note, noted_on, source
    FROM station_notes WHERE station_id = ANY(:ids)
    """
)

_BEST = """
    SELECT * FROM (
        SELECT r.*, row_number() OVER (PARTITION BY r.station_id ORDER BY r.score DESC, r.site_id) AS rank
        FROM ({in_range}) r WHERE r.qualifying
    ) x WHERE x.rank <= :best
    ORDER BY x.station_id, x.rank
"""


def _site(row: Any) -> dict[str, Any]:
    return {
        "site_id": row["site_id"],
        "score": row["score"],
        "area_ha": row["area_ha"],
        "estimated_mw": row["estimated_mw"],
        "verdict": row["verdict"],
        "dist_km": round(row["dist_km"], 2),
        "two_stations": row["two_stations"],
        "second_station_id": row["second_id"],
        "second_station_name": row["second_name"],
        "second_station_km": None if row["second_km"] is None else round(row["second_km"], 2),
        "qualifying": row["qualifying"],
        "lat": row["lat"],
        "lon": row["lon"],
    }


def _res(row: Any) -> dict[str, Any] | None:
    """Wind and PV MW within `radius_km` of the station (OSM estimate), None until the backfill has run."""
    if row is None:
        return None
    return {
        "wind_mw": round(row["wind_mw"], 1),
        "solar_mw": round(row["solar_mw"], 1),
        "wind_objects": row["wind_objects"],
        "solar_objects": row["solar_objects"],
        "radius_km": row["radius_km"],
        "source_id": row["source_id"],
        "as_of": None if row["as_of"] is None else row["as_of"].date().isoformat(),
        "confidence": row["confidence"],
        "verified": load_scoring().stations.verified,
    }


def _notes(row: Any) -> dict[str, Any] | None:
    """The owner's hand note on the station (`pse_stations_notes.csv`), None when there is none."""
    if row is None:
        return None
    return {
        "modernised_year": row["modernised_year"],
        "sections": row["sections"],
        "note": row["note"],
        "date": None if row["noted_on"] is None else row["noted_on"].isoformat(),
        "source": row["source"],
    }


def rules_view(rules: Pse100, max_km: float, min_mw: float) -> dict[str, Any]:
    """The rules as the page shows them: the config plus the two values this call overrides."""
    return {**rules.model_dump(), "max_km": max_km, "min_mw": min_mw}


def top_stations(
    session: Session,
    *,
    max_km: float | None = None,
    min_mw: float | None = None,
    profile: Profile = "pse100",
    limit: int = 100,
) -> dict[str, Any]:
    """Stations with at least one site in range, best first by the configured ranking keys."""
    rules = load_scoring().pse100
    max_km = rules.max_km if max_km is None else max_km
    min_mw = rules.min_mw if min_mw is None else min_mw
    params = _params(rules, max_km, min_mw)
    rows = [
        dict(r)
        for r in session.execute(text(_STATIONS.format(in_range=_in_range(profile))), params).mappings()
    ]
    ids = [r["station_id"] for r in rows]
    lines = {
        r["station_id"]: r
        for r in session.execute(
            _LINES,
            {"ids": ids, "min_v": rules.line_min_voltage_kv * 1000, "end_m": rules.line_end_within_m},
        ).mappings()
    }
    res = {r["station_id"]: r for r in session.execute(_RES, {"ids": ids}).mappings()}
    notes = {r["station_id"]: r for r in session.execute(_NOTES, {"ids": ids}).mappings()}
    best: dict[int, list[dict[str, Any]]] = {}
    for b in session.execute(
        text(_BEST.format(in_range=_in_range(profile))), params | {"best": rules.best_sites}
    ).mappings():
        best.setdefault(b["station_id"], []).append(_site(b))
    items: list[dict[str, Any]] = []
    for r in rows:
        n_lines = int(lines[r["station_id"]]["lines"])
        items.append(
            {
                "station_id": r["station_id"],
                "name": r["name"],
                "operator": r["operator"],
                "voltages_kv": sorted({round(v / 1000) for v in r["voltages"] or []}, reverse=True),
                "lat": r["lat"],
                "lon": r["lon"],
                "lines": n_lines,
                "circuits": int(lines[r["station_id"]]["circuits"]),
                "lines_confidence": "estimated",
                "capacity_note": CAPACITY_NOTE,
                "res": _res(res.get(r["station_id"])),
                "notes": _notes(notes.get(r["station_id"])),
                "sites": r["sites"],
                "verdicts": {v: r[v] for v in VERDICTS},
                "two_station_sites": r["two_station_sites"],
                "two_station_ha": round(float(r["two_station_ha"]), 1),
                "qualifying_sites": r["qualifying_sites"],
                "qualifying_ha": round(float(r["qualifying_ha"]), 1),
                "nearest_km": None if r["nearest_km"] is None else round(r["nearest_km"], 2),
                "best_score": r["best_score"],
                "best_sites": best.get(r["station_id"], []),
            }
        )

    # Each key is "bigger is better"; a missing best score sorts last.
    def key(item: dict[str, Any]) -> tuple[list[float], int]:
        best = -1.0 if item["best_score"] is None else float(item["best_score"])
        value = {
            "two_station_ha": item["two_station_ha"],
            "qualifying_ha": item["qualifying_ha"],
            "best_score": best,
        }
        return [-float(value[k]) for k in rules.ranking], item["station_id"]

    items.sort(key=key)
    return {
        "rules": rules_view(rules, max_km, min_mw),
        "profile": profile,
        "total": len(items),
        "items": items[:limit],
    }


def station_sites(
    session: Session,
    station_id: int,
    *,
    max_km: float | None = None,
    min_mw: float | None = None,
    profile: Profile = "pse100",
    limit: int = 200,
) -> dict[str, Any]:
    """The sites in range of one station, nearest first (red ones included, flagged `qualifying: false`)."""
    rules = load_scoring().pse100
    max_km = rules.max_km if max_km is None else max_km
    min_mw = rules.min_mw if min_mw is None else min_mw
    sql = f"SELECT * FROM ({_in_range(profile, station=True)}) r ORDER BY r.dist_km, r.site_id"
    rows = list(
        session.execute(text(sql), _params(rules, max_km, min_mw) | {"station_id": station_id}).mappings()
    )
    return {"station_id": station_id, "total": len(rows), "items": [_site(r) for r in rows[:limit]]}
