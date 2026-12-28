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
VerdictGroup = Literal["promising", "manual", "red"]
VERDICTS = ("green", "yellow", "red", "manual")
CAPACITY_NOTE = "brak danych o mocy (PSE nie publikuje dla odbiorów)"

# A site is in range of its station within `max_km` (outline to the station point, EPSG:2180). The distance is
# the stored `node_km` (station_link.py), which the pse100 verdict reads too; computing it read every outline.
# Counting and ranking read only the columns of `sites_node_kept_ix` (migration 0032). Any other column of
# `sites`, also one used only in a join, can make Postgres read the table: 134 000 pages and 0.9 s instead of
# 0.1 s on production (28.12.2026).
# `profile` is a Literal, so the column name never comes from the query string.
_IN_RANGE = """
    SELECT s.node_osm_id AS station_id, s.site_id, s.score, s.area_ha, s.estimated_mw,
           s.verdict_{profile} AS verdict, s.node_km AS dist_km,
           s.verdict_{profile} IS DISTINCT FROM 'red' AS qualifying,
           CASE WHEN s.verdict_{profile} IN ('green', 'yellow') THEN 'promising'
                WHEN s.verdict_{profile} = 'red' THEN 'red' ELSE 'manual' END AS verdict_group,
           s.node2_km AS second_km, coalesce(s.node2_km <= :max_km, false) AS two_stations{columns}
    FROM sites s
    JOIN substations n ON n.osm_id = s.node_osm_id{joins}
    WHERE s.kind = 'standard' AND NOT s.excluded AND s.estimated_mw >= :min_mw
      AND n.cls = 'NODE_220_400' AND n.station_class = ANY(:classes)
      AND s.node_km <= :max_km{only}
"""

# What a listed site shows on top: its map point and its second station.
_PLACE_COLUMNS = """,
           s.node2_osm_id AS second_id, n2.name AS second_name,
           ST_X(ST_Transform(n2.geom, 4326)) AS second_lon,
           ST_Y(ST_Transform(n2.geom, 4326)) AS second_lat,
           ST_X(ST_Transform(ST_PointOnSurface(s.geom), 4326)) AS lon,
           ST_Y(ST_Transform(ST_PointOnSurface(s.geom), 4326)) AS lat"""
_PLACE_JOINS = """
    LEFT JOIN substations n2 ON n2.osm_id = s.node2_osm_id"""


def _params(rules: Pse100, max_km: float, min_mw: float) -> dict[str, Any]:
    return {
        "min_mw": min_mw,
        "max_km": max_km,
        "classes": list(rules.station_classes),
    }


def _in_range(profile: Profile) -> str:
    """The sites to count and rank."""
    return _IN_RANGE.format(profile=profile, columns="", joins="", only="")


def _listed(profile: Profile, only: str) -> str:
    """The same sites with what a list shows, for the few rows that `only` keeps."""
    return _IN_RANGE.format(profile=profile, columns=_PLACE_COLUMNS, joins=_PLACE_JOINS, only=only)


_STATIONS = """
    SELECT r.station_id, n.name, n.operator, n.voltages,
           (SELECT v.name FROM admin_units v
            WHERE v.level = 'voivodeship' AND ST_Covers(v.geom, n.geom) LIMIT 1) AS voivodeship,
           ST_X(ST_Transform(n.geom, 4326)) AS lon, ST_Y(ST_Transform(n.geom, 4326)) AS lat,
           count(*) AS sites, count(*) FILTER (WHERE r.verdict = 'green') AS green,
           count(*) FILTER (WHERE r.verdict = 'yellow') AS yellow,
           count(*) FILTER (WHERE r.verdict = 'red') AS red,
           count(*) FILTER (WHERE r.verdict IS NULL OR r.verdict NOT IN ('green', 'yellow', 'red')) AS manual,
           count(*) FILTER (WHERE r.two_stations) AS two_station_sites,
           coalesce(sum(r.area_ha) FILTER (WHERE r.two_stations), 0) AS two_station_ha,
           count(*) FILTER (WHERE r.qualifying) AS qualifying_sites,
           coalesce(sum(r.area_ha) FILTER (WHERE r.qualifying), 0) AS qualifying_ha,
           coalesce(sum(r.area_ha) FILTER (WHERE r.verdict_group = 'manual'), 0) AS to_verify_ha,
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
         AND ST_DWithin(l.geom, n.geom, :end_m)  -- implied by the ends, and it can use the index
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

# Only the ids are ranked; the rows, with their map points, are read for the few that win.
_BEST_IDS = """
    SELECT x.site_id FROM (
        SELECT r.site_id,
               row_number() OVER (PARTITION BY r.station_id ORDER BY r.score DESC, r.site_id) AS rank
        FROM ({in_range}) r WHERE r.qualifying
    ) x WHERE x.rank <= :best
"""
_BEST = "SELECT * FROM ({in_range}) r ORDER BY r.station_id, r.score DESC, r.site_id"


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
        "second_station_lat": row["second_lat"],
        "second_station_lon": row["second_lon"],
        "qualifying": row["qualifying"],
        "gmina": None,
        "lat": row["lat"],
        "lon": row["lon"],
    }


# The gmina of a site, by a point on its surface (the same join as the site list).
_GMINAS = text(
    """
    SELECT s.site_id, g.name FROM sites s
    JOIN admin_units g ON g.level = 'gmina' AND ST_Covers(g.geom, ST_PointOnSurface(s.geom))
    WHERE s.site_id = ANY(:ids)
    """
)


def _add_gminas(session: Session, sites: list[dict[str, Any]]) -> None:
    rows = session.execute(_GMINAS, {"ids": [s["site_id"] for s in sites]}).mappings()
    names = {r["site_id"]: r["name"] for r in rows}
    for site in sites:
        site["gmina"] = names.get(site["site_id"])


def _res(row: Any, verified: bool) -> dict[str, Any] | None:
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
        "verified": verified,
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
    scoring = load_scoring()
    rules = scoring.pse100
    max_km = rules.max_km if max_km is None else max_km
    min_mw = rules.min_mw if min_mw is None else min_mw
    params = _params(rules, max_km, min_mw)
    # Postgres compiles these queries (JIT) for longer than it runs them.
    session.execute(text("SET LOCAL jit = off"))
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
    best_ids = session.scalars(
        text(_BEST_IDS.format(in_range=_in_range(profile))), params | {"best": rules.best_sites}
    ).all()
    for b in session.execute(
        text(_BEST.format(in_range=_listed(profile, " AND s.site_id = ANY(:ids)"))),
        params | {"ids": list(best_ids)},
    ).mappings():
        best.setdefault(b["station_id"], []).append(_site(b))
    _add_gminas(session, [s for sites in best.values() for s in sites])
    items: list[dict[str, Any]] = []
    for r in rows:
        n_lines = int(lines[r["station_id"]]["lines"])
        items.append(
            {
                "station_id": r["station_id"],
                "name": r["name"],
                "operator": r["operator"],
                "voivodeship": r["voivodeship"],
                "voltages_kv": sorted({round(v / 1000) for v in r["voltages"] or []}, reverse=True),
                "lat": r["lat"],
                "lon": r["lon"],
                "lines": n_lines,
                "circuits": int(lines[r["station_id"]]["circuits"]),
                "lines_confidence": "estimated",
                "capacity_note": CAPACITY_NOTE,
                "res": _res(res.get(r["station_id"]), scoring.stations.verified),
                "notes": _notes(notes.get(r["station_id"])),
                "sites": r["sites"],
                "verdicts": {v: r[v] for v in VERDICTS},
                "two_station_sites": r["two_station_sites"],
                "two_station_ha": round(float(r["two_station_ha"]), 1),
                "promising_sites": r["green"] + r["yellow"],
                "to_verify_ha": round(float(r["to_verify_ha"]), 1),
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
            "promising_sites": item["promising_sites"],
            "to_verify_ha": item["to_verify_ha"],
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
    group: VerdictGroup | None = None,
    limit: int = 200,
    offset: int = 0,
) -> dict[str, Any]:
    """The sites in range of one station. Without `group`: all of them, nearest first (red ones included,
    flagged `qualifying: false`). With it: that group only, green before yellow, then by score."""
    rules = load_scoring().pse100
    max_km = rules.max_km if max_km is None else max_km
    min_mw = rules.min_mw if min_mw is None else min_mw
    where = "" if group is None else " WHERE r.verdict_group = :group"
    order = "r.dist_km" if group is None else "(r.verdict = 'green') DESC NULLS LAST, r.score DESC"
    in_range = _listed(profile, " AND n.osm_id = :station_id")
    sql = f"SELECT * FROM ({in_range}) r{where} ORDER BY {order}, r.site_id"
    rows = list(
        session.execute(
            text(sql), _params(rules, max_km, min_mw) | {"station_id": station_id, "group": group}
        ).mappings()
    )
    items = [_site(r) for r in rows[offset : offset + limit]]
    _add_gminas(session, items)
    return {"station_id": station_id, "total": len(rows), "items": items}
