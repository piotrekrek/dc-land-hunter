"""The `top100` report: the best sites of each profile, in the order and with the filter of the app's list.

The app sorts by the site's score, not by the profile's: a profile only filters. So the list is "profile
chosen, group Obiecujące (green or yellow), sorted by score", ties by site id (`SORT_COLUMNS` in
`routers/sites.py`).
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from dclh_pipeline.qa.common import pseudonym, share
from dclh_pipeline.qa.verdicts import PROFILES, explain, rate_again
from dclh_pipeline.scoring.level2 import LAYERS, depth_of, outcome_of
from dclh_pipeline.scoring.rating import RatingRules

LIMIT = 100
SAME_LAND_M = 50.0  # two sites this close are probably one piece of land offered twice
VERDICTS = ("green", "yellow")
SORT_RULE = "kind = standard, not excluded, verdict green or yellow; score descending, then site id"

_TOP = """
    SELECT site_id, powiat, score, scored_at, area_ha, estimated_mw, node_km, node2_km, detail,
           kind, ST_AsBinary(ST_Centroid(geom)) AS centroid,
           verdict_{p} AS verdict, profiles->'{p}' AS profile
    FROM sites
    WHERE kind = 'standard' AND NOT excluded AND verdict_{p} IN ('green', 'yellow')
    ORDER BY score DESC, site_id LIMIT :n
"""
_SAME_LAND = text(
    """
    SELECT a.site_id, b.site_id FROM sites a JOIN sites b
      ON a.site_id < b.site_id AND ST_DWithin(a.geom, b.geom, :m)
    WHERE a.site_id = ANY(:ids) AND b.site_id = ANY(:ids) ORDER BY 1, 2
    """
)


def _value(features: dict[str, Any], key: str) -> Any:
    fact = features.get(key)
    return None if fact is None or fact.get("confidence") == "missing" else fact.get("value")


def _rounded(value: Any, digits: int = 1) -> float | None:
    """Rounded on purpose: exact distances to several known stations would point at the plot."""
    return None if value is None else round(float(value), digits)


def _position(
    row: Any,
    place: int,
    key: bytes,
    before: dict[str, int],
    now: datetime,
    *,
    profile_name: str,
    rating: RatingRules,
) -> dict[str, Any]:
    detail, profile = row.detail, row.profile or {}
    features, score = detail["features"], detail["score"]
    gpz = (features.get("published_gpz") or {}).get("value")
    mw = features.get("published_gpz_headroom_mw")
    zoning = features.get("zoning") or {}
    name = pseudonym(key, row.site_id)
    items = [i for i in score["items"] if i["max_points"] > 0]
    fresh = rate_again(
        rating,
        features=features,
        exclusions=score["exclusions"],
        kind=row.kind,
        centroid=row.centroid,
        node_km=row.node_km,
        node2_km=row.node2_km,
    )[profile_name]
    limits, stations = rating.profiles.thresholds, rating.scoring.pse100
    verify = rating.profiles.unknown_inputs == "verify"
    two_nodes, depth = _two_nodes(row.node_km, row.node2_km, stations.max_km), depth_of(detail)[0]
    return {
        "position": place,
        "previous_position": before.get(name),
        "site": name,
        "voivodeship": (row.powiat or "")[:2] or None,
        "score": row.score,
        "verdict": row.verdict,
        "profile": explain(profile, fresh, limits.green, limits.yellow, verify=verify),
        "area_ha": _rounded(row.area_ha),
        "land_mw_estimate": _rounded(row.estimated_mw, 0),
        "points": {c["category"]: round(c["points"], 1) for c in score["categories"]},
        "dist_line110_km": _rounded(_value(features, "dist_line110_km")),
        "line110_routes_on_map": _value(features, "independent_110_lines_near"),
        "dist_gpz_km": _rounded(_value(features, "dist_gpz110_km")),
        "gpz_class": _gpz_class(features),
        "published_mw": None
        if mw is None
        else {
            "mw": mw["value"],
            "operator": mw["source_id"],
            "as_of": mw["as_of"],
            "station_known": gpz is not None,
            "match": gpz["match"] if gpz else None,
            "dist_km": _rounded(gpz["km"]) if gpz else None,
            "nearer_station_without_data": (gpz["nearer"] is not None) if gpz else None,
        },
        "dist_pse_node_km": _rounded(row.node_km),
        "dist_second_pse_node_km": _rounded(row.node2_km),
        "two_pse_nodes_in_range": None if row.node_km is None else two_nodes == "met",
        "two_pse_nodes_rule": two_nodes,
        "planning": {"value": zoning.get("value"), "source_id": zoning.get("source_id")},
        "depth": depth,
        "level2": {
            layer: outcome_of(
                detail.get("level2"), layer, depth=depth, source=(features.get(fact) or {}).get("source_id")
            )
            for layer, fact in zip(LAYERS, ("soil_class_iii_pct", "zoning"), strict=True)
        },
        "risk_flags": sorted(
            {e["key"] for e in score["exclusions"]} | {r["key"] for r in profile.get("red_flags", [])}
        ),
        "blocking_checks": [c["key"] for c in profile.get("to_check", []) if c["blocking"]],
        "missing": [i["key"] for i in score["items"] if i["confidence"] == "missing"],
        "strengths": [i["key"] for i in sorted(items, key=lambda i: -i["points"])[:3] if i["points"] > 0],
        "weaknesses": [
            i["key"]
            for i in sorted(items, key=lambda i: i["points"] - i["max_points"])[:3]
            if i["points"] < i["max_points"]
        ],
        "scored_days_ago": (now - row.scored_at).days,
    }


def _two_nodes(first: float | None, second: float | None, max_km: float) -> str:
    """Whether two PSE stations are in range, or why not."""
    if first is None:
        return "stations_not_measured"
    if first > max_km:
        return "no_station_in_range"
    if second is None:
        return "no_second_station_known"
    return "met" if second <= max_km else "second_station_too_far"


def _gpz_class(features: dict[str, Any]) -> str | None:
    """Whose the nearest GPZ is: the one at `dist_gpz110_km` is the operator's or of an unknown owner."""
    nearest, operator = _value(features, "dist_gpz110_km"), _value(features, "dist_gpz110_operator_km")
    if nearest is None:
        return None
    return "operator_gpz" if operator is not None and operator <= nearest else "unknown"


def _summary(
    rows: list[dict[str, Any]], old: list[dict[str, Any]] | None, twins: list[list[str]]
) -> dict[str, Any]:
    names = [r["site"] for r in rows]
    was = {r["site"]: r for r in old} if old is not None else None
    regions = Counter(r["voivodeship"] or "unknown" for r in rows)
    return {
        "listed": len(rows),
        "shortfall": LIMIT - len(rows),  # never padded with sites of another verdict
        "verdicts": dict(Counter(r["verdict"] for r in rows)),
        "verdicts_reproduced": sum(r["profile"]["reproduced"] for r in rows),
        "main_causes": dict(Counter(r["profile"]["main_cause"] for r in rows).most_common()),
        "new": None if was is None else [n for n in names if n not in was],
        "dropped": None if was is None else [n for n in was if n not in set(names)],
        "verdict_changes": None
        if was is None
        else [
            {"site": r["site"], "from": was[r["site"]]["verdict"], "to": r["verdict"]}
            for r in rows
            if r["site"] in was and was[r["site"]]["verdict"] != r["verdict"]
        ],
        "missing": {
            k: share(n, len(rows), "listed sites")
            for k, n in Counter(m for r in rows for m in r["missing"]).most_common()
        },
        "by_voivodeship": {k: share(n, len(rows), "listed sites") for k, n in regions.most_common()},
        "possibly_the_same_land": twins,
    }


def top100_data(
    session: Session, key: bytes, now: datetime, previous: dict[str, Any] | None, rating: RatingRules
) -> dict[str, Any]:
    out: dict[str, Any] = {"sort_and_filter": SORT_RULE, "same_land_rule_m": SAME_LAND_M, "profiles": {}}
    for profile in PROFILES:
        found = session.execute(text(_TOP.format(p=profile)), {"n": LIMIT}).all()
        ids = [r.site_id for r in found]
        pairs = session.execute(_SAME_LAND, {"ids": ids, "m": SAME_LAND_M}).all()
        old = previous["data"]["profiles"][profile]["positions"] if previous else None
        before = {r["site"]: r["position"] for r in old or []}
        rows = [
            _position(r, i, key, before, now, profile_name=profile, rating=rating)
            for i, r in enumerate(found, start=1)
        ]
        twins = [[pseudonym(key, a), pseudonym(key, b)] for a, b in pairs]
        out["profiles"][profile] = {"summary": _summary(rows, old, twins), "positions": rows}
    return out
