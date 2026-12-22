"""Confirmed "Teren zabudowany" reports on stored JSON, without a database (`dclh_pipeline/built_up.py`)."""

from __future__ import annotations

import json

import pytest

from dclh_pipeline import built_up
from dclh_pipeline.rescore import needs_write, patch_site, rescored_row
from tests.unit.test_rescore import CFG, GEOM, NODE_1_KM, _stored
from tests.unit.test_rescore import PROFILES as PROFILES_CFG

AT = "2026-12-22T10:00:00+00:00"
PROFILES = {
    "built": {"profile": "built", "category": "green", "score": 80.0, "blockers": []},
    "container": {
        "profile": "container",
        "category": "red",
        "score": 40.0,
        "blockers": [{"key": "area", "text_pl": "za mała", "source_id": None, "as_of": None}],
    },
}


def test_a_held_score_has_no_points_and_the_breakdown_says_why() -> None:
    _, score = _stored()
    held = built_up.hold_score(score, AT)
    assert (held["score"], held["upside_score"], held["excluded"]) == (0.0, 0.0, True)
    assert held["items"][-1]["points"] == -score["score"]
    assert held["exclusions"][-1]["mode"] == "exclude"
    assert built_up.held_at(held) == AT and built_up.held_at(score) is None


def test_hold_and_release_are_inverses_and_idempotent() -> None:
    _, score = _stored()
    held = built_up.hold_score(score, AT)
    assert built_up.hold_score(held, "2027-01-01T00:00:00+00:00") == held
    assert built_up.release_score(held) == score == built_up.release_score(score)
    red = built_up.hold_profiles(PROFILES, AT)
    assert {v["category"] for v in red.values()} == {"red"}
    assert all(v["blockers"][0]["key"] == built_up.KEY for v in red.values())
    assert built_up.hold_profiles(red, AT) == red
    assert built_up.release_profiles(red) == PROFILES


def test_release_keeps_another_exclusion() -> None:
    _, score = _stored()
    outside = {"key": "outside_aoi", "mode": "exclude", "reason_pl": "poza", "penalty_points": 0.0}
    held = built_up.hold_score(score | {"exclusions": [outside]}, AT)
    released = built_up.release_score(held)
    assert released["excluded"] is True and released["exclusions"] == [outside]


def test_a_full_rescore_keeps_the_hold() -> None:
    features, score = _stored()
    held = built_up.hold_score(score, AT)
    row = rescored_row(features, CFG, held)
    assert (row["score"], row["upside_score"], row["excluded"]) == (0.0, 0.0, True)
    stored = json.loads(row["score_json"])
    assert built_up.held_at(stored) == AT
    # What comes back after an undo is today's score, not the one from before the rescore.
    assert built_up.release_score(stored)["score"] == rescored_row(features, CFG)["score"]
    again = rescored_row(features, CFG, stored)
    assert not needs_write(stored, again, (0.0, again["large_campus"], True))


@pytest.mark.parametrize(
    ("parcels", "area_ha", "covered"),
    [
        (["a", "b"], 12.0, True),  # the same land
        (["a"], 6.0, True),  # a part of it
        (["a", "b", "c"], 15.0, True),  # with a parcel added
        (["a", "b", "c", "d", "e"], 20.0, True),  # many small parcels added, still mostly the reported land
        (["a", "b", "c", "d", "e"], 60.0, False),  # a much larger site
        (["a", "c", "d"], 13.0, False),  # one of two reported parcels, a minority of the site
        (["x"], 12.0, False),
        ([], 12.0, False),
    ],
)
def test_which_re_cut_sites_a_report_covers(parcels: list[str], area_ha: float, covered: bool) -> None:
    report = built_up.Report("s", frozenset({"a", "b"}), 12.0, AT)
    assert report.covers(parcels, area_ha) is covered


def test_the_telecom_rescore_patches_the_score_below_the_hold() -> None:
    features, score = _stored()
    plain = patch_site(features, score, GEOM, NODE_1_KM, CFG, PROFILES_CFG)
    held = patch_site(features, built_up.hold_score(score, AT), GEOM, NODE_1_KM, CFG, PROFILES_CFG)
    assert (held["score"], held["upside_score"], held["verdict_built"]) == (0.0, 0.0, "red")
    assert built_up.release_score(json.loads(held["score_json"])) == json.loads(plain["score_json"])
