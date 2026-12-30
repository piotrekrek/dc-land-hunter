"""Why a site has its verdict: the profile's own score, what keeps it from green, what blocks it.

The stored verdict has the blockers, the checks and the score. What caps it at yellow and the score range are
not stored (`rating.NOT_STORED`), so the site is rated again from its stored features with today's rules, and
the answer is compared with the stored one.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from typing import Any

from shapely import wkb

from dclh_pipeline import built_up
from dclh_pipeline.profiles import SCORE_RANGE, Category, ProfileVerdict, features_from_detail
from dclh_pipeline.qa.common import share
from dclh_pipeline.scoring.rating import RatingRules

PROFILES = ("built", "container", "pse100")
LISTED = ("green", "yellow")
BELOW_GREEN = "score_below_green"
BELOW_YELLOW = "score_below_yellow"


def rate_again(
    rating: RatingRules,
    *,
    features: Mapping[str, Any],
    exclusions: list[dict[str, Any]] | None,
    kind: str,
    centroid: bytes | memoryview | None,
    node_km: float | None,
    node2_km: float | None,
) -> dict[str, ProfileVerdict]:
    """The verdicts of a stored site by today's rules, as `reprofile` makes them.

    The report role may not read parcel ids, so the gmina's plan status is left out. It only words the check
    of a site without a zoning answer, never the category or the caps.
    """
    return rating.verdicts(
        features_from_detail(dict(features)),
        exclusions or [],
        rating.of(kind, None if centroid is None else wkb.loads(bytes(centroid))),
        parcel_id=None,
        node_km=node_km,
        node2_km=node2_km,
    )


def causes(
    stored: Mapping[str, Any], fresh: ProfileVerdict | None, green: float, yellow: float
) -> tuple[str, list[str]]:
    """(main cause, every cause) of a stored verdict that is not green.

    Red: its blockers, else the score. Manual: the checks that must be answered. Yellow: what caps it (from
    `fresh`) and a score under the green threshold. The main one is the first; ("none", []) for green.
    """
    category = stored["category"]
    if category == Category.GREEN:
        return "none", []
    if category == Category.RED:
        found = [b["key"] for b in stored["blockers"]] or [BELOW_YELLOW]
    elif category == Category.MANUAL:
        found = [c["key"] for c in stored["to_check"] if c["blocking"]]
    else:
        found = list(fresh.caps) if fresh is not None else []
        decided = any(c["key"] == SCORE_RANGE for c in stored["to_check"])
        if stored["score"] < green or decided:
            found.append(BELOW_GREEN)
    found = list(dict.fromkeys(found)) or ["unexplained"]
    return found[0], found


def before_caps(score: float, green: float, yellow: float) -> str:
    return "green" if score >= green else "yellow" if score >= yellow else "red"


def explain(
    stored: Mapping[str, Any], fresh: ProfileVerdict, green: float, yellow: float, *, verify: bool
) -> dict[str, Any]:
    """One site's verdict in one profile, next to the score of the list."""
    main, found = causes(stored, fresh, green, yellow)
    decides = fresh.score_low if verify and fresh.score_low is not None else stored["score"]
    return {
        "score": stored["score"],
        "score_low": fresh.score_low,
        "score_high": fresh.score_high,
        "score_alone_gives": before_caps(decides, green, yellow),
        "main_cause": main,
        "causes": found,
        "caps": list(fresh.caps),
        "blockers": [b["key"] for b in stored["blockers"]],
        "unknown": [c["key"] for c in stored["to_check"] if c["text_pl"].startswith("Brak danych")],
        "held_by_admin": any(b["key"] == built_up.KEY for b in stored["blockers"]),
        "reproduced": fresh.category.value == stored["category"],
    }


class VerdictCounter:
    """The causes over every active standard site. One main cause a site, so they add up to the population."""

    def __init__(self, rating: RatingRules) -> None:
        self.rating = rating
        self.population = 0
        self.main: dict[str, Counter[tuple[str, str]]] = {p: Counter() for p in PROFILES}
        self.also: dict[str, Counter[tuple[str, str]]] = {p: Counter() for p in PROFILES}
        self.repeated: dict[str, Counter[str]] = {p: Counter() for p in PROFILES}

    def add(self, row: Any) -> None:
        if row.kind != "standard" or row.excluded:
            return
        self.population += 1
        profiles = row.profiles or {}
        fresh: dict[str, ProfileVerdict] = {}
        if row.listed_features is not None:  # only the listed ones: the others explain themselves
            fresh = rate_again(
                self.rating,
                features=row.listed_features,
                exclusions=row.exclusions,
                kind=row.kind,
                centroid=row.centroid,
                node_km=row.node_km,
                node2_km=row.node2_km,
            )
        limits = self.rating.profiles.thresholds
        for profile in PROFILES:
            stored = profiles.get(profile)
            if stored is None:
                self.main[profile][("missing", "no_verdict_stored")] += 1
                continue
            again = fresh.get(profile)
            main, found = causes(stored, again, limits.green, limits.yellow)
            self.main[profile][(stored["category"], main)] += 1
            self.also[profile].update((stored["category"], k) for k in found)
            if again is not None and stored["category"] in LISTED:
                same = again.category.value == stored["category"]
                self.repeated[profile]["equal" if same else "different"] += 1

    def report(self) -> dict[str, Any]:
        def by_category(counts: Counter[tuple[str, str]]) -> dict[str, dict[str, int]]:
            out: dict[str, dict[str, int]] = {}
            for (category, key), n in sorted(counts.items(), key=lambda kv: (kv[0][0], -kv[1], kv[0][1])):
                out.setdefault(category, {})[key] = n
            return out

        return {
            p: {
                "main_cause": by_category(self.main[p]),
                "main_cause_sums_to_population": sum(self.main[p].values()) == self.population,
                "every_cause": by_category(self.also[p]),
                "listed_verdicts_reproduced": {
                    **share(self.repeated[p]["equal"], sum(self.repeated[p].values()), "green and yellow"),
                    "different": self.repeated[p]["different"],
                },
            }
            for p in PROFILES
        }
