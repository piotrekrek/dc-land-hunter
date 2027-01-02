"""The `scoring` report: how the scores are spread, why sites fall out, and whether the 110 kV count holds."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any

import numpy as np
from shapely import wkb
from shapely.geometry.base import BaseGeometry
from sqlalchemy import text
from sqlalchemy.orm import Session

from dclh_pipeline.config import ScoringConfig, load_scoring
from dclh_pipeline.model.features import (
    M_PER_KM,
    GridIndex,
    Line,
    build_grid_index,
    count_lines,
    independent_lines_fact,
)
from dclh_pipeline.qa.common import share
from dclh_pipeline.qa.scan import LAYERS, SiteRow
from dclh_pipeline.scoring.level2 import KIMPZP, KIUG, RETRY, Outcome, outcome_of

PROFILES = ("built", "container", "pse100")
LEVEL2 = (KIUG, KIMPZP)
LEVEL2_KEYS = (*(o.value for o in Outcome), "never_asked", "answered_before_records", "no_record")
PERCENTILES = (10, 25, 50, 75, 90, 95, 99)
BIN = 5
RECOUNT_SAMPLE = 2000
AGE_DAYS = (7, 30, 60, 90)
# A green verdict with one of these layers unknown rests on a gap somebody should close first.
CRITICAL_LAYERS = (
    "grid_lines", "published_mw", "zoning", "soil_iii", "flood", "nature", "housing_distance", "buildings",
)  # fmt: skip
_COUNT_IN_TEXT = re.compile(r"(?:wykryto\s+)?(\d+)\s+(?:niezależn\w+\s+)?(?:tras|lini)", re.IGNORECASE)


class ScoreSpread:
    """Scores of one group of sites."""

    def __init__(self) -> None:
        self.scores: list[float] = []
        self.missing = 0

    def add(self, score: float | None) -> None:
        if score is None:
            self.missing += 1
        else:
            self.scores.append(float(score))

    def report(self) -> dict[str, Any]:
        values = np.array(self.scores)
        bins = np.clip((values // BIN).astype(int), 0, 100 // BIN)  # the last bin holds exactly 100
        counts = np.bincount(bins, minlength=100 // BIN + 1) if len(values) else [0] * (100 // BIN + 1)
        histogram = {f"{lo}-{lo + BIN}": int(counts[lo // BIN]) for lo in range(0, 100, BIN)}
        histogram["100"] = int(counts[-1])
        population = len(values) + self.missing
        out: dict[str, Any] = {
            "population": population,
            "missing_score": self.missing,
            "histogram": histogram,
            "histogram_rule": "lower bound included, upper bound not; 100 on its own",
            "histogram_sums_to_population": sum(histogram.values()) + self.missing == population,
        }
        if not len(values):
            return out | {"min": None, "max": None, "mean": None, "percentiles": None}
        marks = np.percentile(values, PERCENTILES)
        return out | {
            "min": round(float(values.min()), 2),
            "max": round(float(values.max()), 2),
            "mean": round(float(values.mean()), 3),
            "percentiles": {f"p{p}": round(float(v), 2) for p, v in zip(PERCENTILES, marks, strict=True)},
        }


def text_count(explanation: str) -> int | None:
    """The number of 110 kV lines a card text names; 0 for "nie wykryto", None when it names none."""
    if "nie wykryto" in explanation or explanation.lower().startswith("brak"):
        return 0
    found = _COUNT_IN_TEXT.search(explanation)
    return int(found.group(1)) if found else None


class ScoringCounter:
    def __init__(self) -> None:
        self.groups = {(kind, ex): ScoreSpread() for kind in ("standard", "small") for ex in (False, True)}
        self.categories: dict[str, list[float]] = {}
        self.category_max: dict[str, float] = {}
        self.verdicts: dict[str, Counter[str]] = {p: Counter() for p in PROFILES}
        self.exclusions: Counter[str] = Counter()
        self.red_flags: Counter[str] = Counter()
        self.greens: Counter[str] = Counter()
        self.green_gaps: dict[str, Counter[str]] = {p: Counter() for p in PROFILES}
        self.greens_with_gap: Counter[str] = Counter()
        self.scored_at: list[datetime] = []
        self.lines: Counter[int | None] = Counter()
        self.grid_dates: Counter[str] = Counter()
        self.bonus_mismatch = 0
        self.text_mismatch = 0
        self.text_without_number = 0
        self.level2: dict[str, Counter[str]] = {layer: Counter() for layer in LEVEL2}
        self.answered_at: dict[str, list[datetime]] = {layer: [] for layer in LEVEL2}

    def add(self, row: SiteRow) -> None:
        self.groups[(row.kind, row.excluded)].add(row.score)
        if row.kind != "standard":
            return
        keys = {e["key"]: e["mode"] for e in row.exclusions or []}
        if row.excluded:
            self.exclusions.update(k for k, mode in keys.items() if mode == "exclude")
            return
        self.red_flags.update(k for k, mode in keys.items() if mode == "penalty")
        for c in row.categories or []:
            self.categories.setdefault(c["category"], []).append(float(c["points"]))
            self.category_max[c["category"]] = max(
                self.category_max.get(c["category"], 0.0), float(c["max_points"])
            )
        known = set(row.known)
        gaps = [layer for layer in CRITICAL_LAYERS if LAYERS[layer] not in known]
        for profile, verdict in zip(
            PROFILES, (row.verdict_built, row.verdict_container, row.verdict_pse100), strict=True
        ):
            self.verdicts[profile][verdict or "missing"] += 1
            if verdict == "green":
                self.greens[profile] += 1
                self.greens_with_gap[profile] += bool(gaps)
                self.green_gaps[profile].update(gaps)
        self.scored_at.append(row.scored_at)
        self._lines(row)
        self._level2(row)

    def _level2(self, row: SiteRow) -> None:
        for layer, source in ((KIUG, row.soil_source), (KIMPZP, row.zoning_source)):
            self.level2[layer][outcome_of(row.level2, layer, depth=row.depth, source=source)] += 1
            if ok_at := ((row.level2 or {}).get(layer) or {}).get("ok_at"):
                self.answered_at[layer].append(datetime.fromisoformat(ok_at))

    def _lines(self, row: SiteRow) -> None:
        value = (row.lines or {}).get("value")
        self.lines[value] += 1
        if value is None:
            return
        self.grid_dates[((row.lines or {}).get("as_of") or "unknown")[:10]] += 1
        item = row.n1 or {}
        self.bonus_mismatch += (float(item.get("points") or 0) > 0) != (value >= 2)
        named = text_count(str(item.get("explanation_pl") or ""))
        self.text_without_number += named is None
        # The text says "at least two" by naming the count, so any other number is a contradiction.
        self.text_mismatch += named is not None and named != value


def load_line_index(session: Session) -> tuple[GridIndex, datetime | None]:
    """The 110 kV lines the database holds, which is what the last grid refresh loaded."""
    rows = session.execute(
        text("SELECT osm_id, voltage, ST_AsBinary(geom), name, ref, operator, circuits, as_of FROM lines")
    ).all()
    lines = [Line(r[0], r[1], wkb.loads(bytes(r[2])), name=r[3], ref=r[4], operator=r[5]) for r in rows]
    as_of = max((r[7] for r in rows if r[7] is not None), default=None)
    return build_grid_index([], lines, as_of=as_of, source_id="osm_power"), as_of


def lines_in_polygon_circle(site: BaseGeometry, grid: GridIndex, cfg: ScoringConfig) -> int:
    """The count as searches made it before 29.12.2026 (#346), to tell that change from a real difference."""
    radius = cfg.grid.two_independent_110_lines_within_km * M_PER_KM
    circle = site.buffer(radius)
    index = grid.line110_physical
    near = {i for i, g in zip(index.ids, index.geoms.geoms, strict=True) if circle.intersects(g)}
    return count_lines(near, grid.line110_names)


def recount_lines(session: Session, sample: int = RECOUNT_SAMPLE) -> dict[str, Any]:
    """Count the 110 kV lines again for a fixed sample of active standard sites, from the stored lines.

    A site measured on another OSM extract may differ because the map changed; one measured on the same
    extract may differ only because of the code.
    """
    grid, grid_as_of = load_line_index(session)
    cfg = load_scoring()
    rows = session.execute(
        text(
            "SELECT ST_AsBinary(geom), detail->'features'->'independent_110_lines_near' FROM sites "
            "WHERE kind = 'standard' AND NOT excluded AND geom IS NOT NULL ORDER BY md5(site_id) LIMIT :n"
        ),
        {"n": sample},
    ).all()
    out = {"same_extract": Counter[str](), "older_extract": Counter[str]()}
    differences: Counter[int] = Counter()
    old_circle = 0
    for geom, stored in rows:
        site = wkb.loads(bytes(geom))
        fact = independent_lines_fact(site, grid, cfg)
        value = (stored or {}).get("value")
        as_of = (stored or {}).get("as_of")
        same = as_of is not None and grid_as_of is not None and datetime.fromisoformat(as_of) == grid_as_of
        group = out["same_extract" if same else "older_extract"]
        if fact is None or value is None:
            group["not_comparable"] += 1
        elif fact.value == value:
            group["equal"] += 1
        else:
            group["different"] += 1
            differences[int(value) - fact.value] += 1
            old_circle += lines_in_polygon_circle(site, grid, cfg) == value
    return {
        "sample": len(rows),
        "sample_rule": f"the first {sample} active standard sites by md5(site_id); the same ones every time",
        "grid_in_database": grid_as_of.date().isoformat() if grid_as_of else None,
        **{name: {k: c[k] for k in ("equal", "different", "not_comparable")} for name, c in out.items()},
        "stored_minus_recounted": {str(k): n for k, n in sorted(differences.items())},
        "explained_by_the_old_circle": old_circle,
        "reading": "different on the same extract: the code or the stored count is wrong. On an older "
        "extract the map may simply have changed; the next search of the powiat updates it. "
        "explained_by_the_old_circle counts the differences that come back with the circle used before "
        "29.12.2026: a polygon up to 4 m inside the 3 km, so a line just within reach was missed.",
    }


def _top(counter: Counter[str], of: int, of_what: str, n: int = 15) -> list[dict[str, Any]]:
    return [{"key": k, **share(c, of, of_what)} for k, c in counter.most_common(n)]


def _ages(scored_at: Sequence[datetime], now: datetime) -> dict[str, Any]:
    total = len(scored_at)
    out: dict[str, Any] = {
        f"up_to_{d}_days": share(
            sum(now - t <= timedelta(days=d) for t in scored_at), total, "active standard sites"
        )
        for d in AGE_DAYS
    }
    return out | {
        "oldest": min(scored_at).isoformat() if scored_at else None,
        "newest": max(scored_at).isoformat() if scored_at else None,
        "meaning": "time since the site was last scored; its sources can be older (report `sources`)",
    }


def _lines_section(c: ScoringCounter, active: int, recount: dict[str, Any]) -> dict[str, Any]:
    known = {k: n for k, n in c.lines.items() if k is not None}
    high = {str(k): n for k, n in sorted(known.items()) if k >= 10}
    return {
        "missing": share(c.lines[None], active, "active standard sites"),
        "zero": share(known.get(0, 0), active, "active standard sites"),
        "one": share(known.get(1, 0), active, "active standard sites"),
        "two_or_more": share(sum(n for k, n in known.items() if k >= 2), active, "active standard sites"),
        "histogram_below_10": {str(k): known.get(k, 0) for k in range(10)},
        "histogram_from_10": high,
        "max": max(known, default=None),
        "count_vs_n1_points_mismatch": c.bonus_mismatch,
        "count_vs_stored_text_mismatch": c.text_mismatch,
        "stored_text_without_a_number": c.text_without_number,
        "grid_extract_dates": dict(sorted(c.grid_dates.items())),
        "recount": recount,
    }


def _level2_section(c: ScoringCounter, active: int, now: datetime) -> dict[str, Any]:
    """Each active standard site once per service, so the counts add up to the population."""
    return {
        layer: {
            "outcomes": {k: share(c.level2[layer][k], active, "active standard sites") for k in LEVEL2_KEYS},
            "sums_to_population": sum(c.level2[layer].values()) == active,
            "attempted": sum(n for k, n in c.level2[layer].items() if k != "never_asked"),
            "to_ask_again_soon": sum(c.level2[layer][o.value] for o in RETRY),
            "last_answer_days_ago": None
            if not (days := sorted((now - t).days for t in c.answered_at[layer]))
            else {"median": days[len(days) // 2], "max": days[-1], "sites": len(days)},
        }
        for layer in LEVEL2
    }


def scoring_data(c: ScoringCounter, recount: dict[str, Any], now: datetime) -> dict[str, Any]:
    active = c.groups[("standard", False)]
    n_active = len(active.scores) + active.missing
    excluded = c.groups[("standard", True)]
    n_excluded = len(excluded.scores) + excluded.missing
    return {
        "totals": {
            "standard_active": n_active,
            "standard_excluded": n_excluded,
            "small_active": len(c.groups[("small", False)].scores) + c.groups[("small", False)].missing,
            "small_excluded": len(c.groups[("small", True)].scores) + c.groups[("small", True)].missing,
        },
        "scores": {f"{k}_{'excluded' if ex else 'active'}": s.report() for (k, ex), s in c.groups.items()},
        "points_by_category": {
            name: {
                "sites": len(points),
                "max_points": round(c.category_max[name], 2),
                "mean": round(float(np.mean(points)), 3),
                "median": round(float(np.median(points)), 2),
                "p10": round(float(np.percentile(points, 10)), 2),
                "p90": round(float(np.percentile(points, 90)), 2),
            }
            for name, points in sorted(c.categories.items())
        },
        "verdicts": {
            p: {v: share(n, n_active, "active standard sites") for v, n in sorted(c.verdicts[p].items())}
            for p in PROFILES
        },
        "top_exclusion_reasons": _top(c.exclusions, n_excluded, "excluded standard sites"),
        "top_red_flags": _top(c.red_flags, n_active, "active standard sites"),
        "green_with_critical_gap": {
            p: {
                **share(c.greens_with_gap[p], c.greens[p], f"green verdicts of {p}"),
                "gaps": dict(c.green_gaps[p].most_common()),
            }
            for p in PROFILES
        },
        "critical_layers": list(CRITICAL_LAYERS),
        "score_age": _ages(c.scored_at, now),
        "level2": _level2_section(c, n_active, now),
        "lines_110kv": _lines_section(c, n_active, recount),
    }


def scoring_changes(old: dict[str, Any] | None, new: dict[str, Any]) -> dict[str, Any]:
    """New report minus the previous one made from other data; the reader sees why they may differ."""
    if old is None:
        return {"previous_snapshot_id": None, "reason": "no earlier snapshot to compare with"}
    if old["schema_version"] != new["schema_version"]:
        return {"previous_snapshot_id": old["snapshot_id"], "reason": "the report format changed"}
    a, b = old["data"], new["data"]
    before, after = a["scores"]["standard_active"], b["scores"]["standard_active"]

    def delta(x: float | None, y: float | None) -> float | None:
        return None if x is None or y is None else round(y - x, 3)

    marks = {
        p: delta((before["percentiles"] or {}).get(p), (after["percentiles"] or {}).get(p))
        for p in (f"p{x}" for x in PERCENTILES)
    }
    return {
        "previous_snapshot_id": old["snapshot_id"],
        "previous_generated_at_utc": old["generated_at_utc"],
        "scoring_config_changed": old["scoring_config_version"] != new["scoring_config_version"],
        "application_changed": old["application_commit"] != new["application_commit"],
        "standard_active": after["population"] - before["population"],
        "mean": delta(before["mean"], after["mean"]),
        "percentiles": marks,
        "verdicts": {
            p: {
                v: b["verdicts"][p].get(v, {"n": 0})["n"] - a["verdicts"][p].get(v, {"n": 0})["n"]
                for v in sorted(set(a["verdicts"][p]) | set(b["verdicts"][p]))
            }
            for p in PROFILES
        },
    }
