"""rescore-telecom: the fibre node distance is backfilled and moves the stored score by its own effect only."""

from __future__ import annotations

import json
from typing import Any

import pytest
from shapely.geometry import Point, box

from dclh_pipeline.config import ScoringConfig, load_profiles, load_scoring
from dclh_pipeline.model.features import GeomIndex, Layer, SiteLayers, build_site_features
from dclh_pipeline.model.provenance import Confidence
from dclh_pipeline.model.sites import Site
from dclh_pipeline.profiles import features_from_detail
from dclh_pipeline.rescore import (
    RescoreStats,
    needs_write,
    patch_site,
    rescored_row,
    with_telecom_thresholds,
)
from dclh_pipeline.scoring.engine import score_site
from dclh_pipeline.scoring.rating import to_jsonable
from dclh_pipeline.sources.uke import DATA_AS_OF

CFG: ScoringConfig = load_scoring()
PROFILES = load_profiles()
GEOM = box(0, 0, 400, 250)  # 10 ha
NODE_1_KM = Layer("uke", GeomIndex([Point(1400, 100)]), DATA_AS_OF, Confidence.ESTIMATED)


def _stored() -> tuple[dict[str, Any], dict[str, Any]]:
    """A site as an old search stored it: no node distance, and a score from older rules (+3 on grid_node)."""
    site = Site("s", None, ("p",), GEOM, 10.0, 0.6, 60.0, needs_split_suggestion=False)
    features = build_site_features(site, SiteLayers(), CFG)
    score = to_jsonable(score_site(features, CFG))
    score["score"] += 3.0
    score["upside_score"] += 3.0
    score["items"][0]["points"] += 3.0
    return json.loads(json.dumps(to_jsonable(features))), score


def test_only_the_telecom_effect_is_added_to_the_stored_score() -> None:
    features, score = _stored()
    patched = patch_site(features, score, GEOM, NODE_1_KM, CFG, PROFILES)
    new_score = json.loads(patched["score_json"])
    telecom = next(i for i in new_score["items"] if i["key"] == "conn_telecom")
    assert telecom["confidence"] == "estimated" and telecom["source_id"] == "uke"
    assert telecom["points"] == telecom["max_points"] > 0  # 1 km: inside the full-points band
    assert patched["score"] == pytest.approx(score["score"] + telecom["points"])
    assert patched["completeness"] > score["completeness"]
    # The older rules' points elsewhere are kept, not silently recomputed.
    assert new_score["items"][0] == score["items"][0]
    assert [i["key"] for i in new_score["items"]] == [i["key"] for i in score["items"]]
    conn = next(c for c in new_score["categories"] if c["category"] == "connectivity")
    old_conn = next(c for c in score["categories"] if c["category"] == "connectivity")
    assert conn["points"] == pytest.approx(old_conn["points"] + telecom["points"])
    assert json.loads(patched["features_json"])["dist_telecom_node_km"]["value"] == pytest.approx(1.0)


def test_running_it_again_changes_nothing() -> None:
    features, score = _stored()
    once = patch_site(features, score, GEOM, NODE_1_KM, CFG, PROFILES)
    twice = patch_site(
        json.loads(once["features_json"]), json.loads(once["score_json"]), GEOM, NODE_1_KM, CFG, PROFILES
    )
    assert twice["score"] == pytest.approx(once["score"])
    assert twice["completeness"] == pytest.approx(once["completeness"])
    a, b = json.loads(once["score_json"]), json.loads(twice["score_json"])
    assert a["items"] == b["items"] and a["categories"] == b["categories"]
    assert twice["features_json"] == once["features_json"]


NODE_5_KM = Layer("uke", GeomIndex([Point(5400, 100)]), DATA_AS_OF, Confidence.ESTIMATED)


def _points(patched: dict[str, Any]) -> float:
    return next(i["points"] for i in json.loads(patched["score_json"])["items"] if i["key"] == "conn_telecom")


def test_a_threshold_change_moves_the_score_by_the_telecom_difference_only() -> None:
    old_cfg = with_telecom_thresholds(CFG, 2, 15)
    features, score = _stored()
    on_old = patch_site(
        features, score, GEOM, NODE_5_KM, old_cfg, PROFILES
    )  # backfilled by the old thresholds
    stored_features, stored_score = json.loads(on_old["features_json"]), json.loads(on_old["score_json"])
    moved = patch_site(stored_features, stored_score, GEOM, NODE_5_KM, CFG, PROFILES, previous=old_cfg)
    assert _points(moved) < _points(on_old)  # 5 km: fewer points under 1 / 8 km than under 2 / 15 km
    assert moved["score"] == pytest.approx(on_old["score"] + _points(moved) - _points(on_old))
    assert (
        json.loads(moved["score_json"])["items"][0] == stored_score["items"][0]
    )  # older grid_node points kept
    # A second run with the same `previous` finds the new points already stored and changes nothing.
    again = patch_site(
        json.loads(moved["features_json"]),
        json.loads(moved["score_json"]),
        GEOM,
        NODE_5_KM,
        CFG,
        PROFILES,
        previous=old_cfg,
    )
    assert again["score"] == pytest.approx(moved["score"])
    a, b = json.loads(again["score_json"]), json.loads(moved["score_json"])
    assert a["items"] == b["items"]
    for x, y in zip(a["categories"], b["categories"], strict=True):
        assert x["points"] == pytest.approx(y["points"])
        assert x["upside_points"] == pytest.approx(y["upside_points"])


def test_without_previous_a_threshold_change_is_not_applied() -> None:
    """Without `previous` the stored telecom points stay in the score; the guard is the explicit flag."""
    old_cfg = with_telecom_thresholds(CFG, 2, 15)
    features, score = _stored()
    on_old = patch_site(features, score, GEOM, NODE_5_KM, old_cfg, PROFILES)
    plain = patch_site(
        json.loads(on_old["features_json"]), json.loads(on_old["score_json"]), GEOM, NODE_5_KM, CFG, PROFILES
    )
    assert plain["score"] == pytest.approx(on_old["score"])


# --- rescore-all --------------------------------------------------------------------------------------------


def test_a_full_rescore_applies_todays_rules_to_every_item() -> None:
    """The stale +3 on grid_node from older rules goes away; the result equals a fresh score of the features."""
    features, score = _stored()
    fresh = score_site(features_from_detail(features), CFG)
    row = rescored_row(features, CFG)
    assert row["score"] == pytest.approx(fresh.score) == pytest.approx(score["score"] - 3.0)
    assert json.loads(row["score_json"])["items"][0]["points"] == pytest.approx(fresh.items[0].points)
    assert row["large_campus"] is fresh.large_campus is False  # a 60 MW target is not a large campus


def test_a_stale_large_campus_flag_is_counted_and_cleared() -> None:
    features, score = _stored()
    row = rescored_row(features, CFG)
    stats = RescoreStats()
    stats.add((score["score"], True, False), row)  # stored with the old "Duży kampus" flag
    assert stats.changed == 1
    assert (stats.large_campus_before, stats.large_campus_after) == (1, 0)


def test_an_unchanged_site_is_not_counted_as_changed() -> None:
    features, _ = _stored()
    row = rescored_row(features, CFG)
    stats = RescoreStats()
    stats.add((row["score"], row["large_campus"], row["excluded"]), row)
    assert stats.changed == 0 and stats.fell_below_60 == stats.rose_to_60 == 0


def test_crossing_60_is_counted_both_ways() -> None:
    features, _ = _stored()
    row = rescored_row(features, CFG) | {"score": 59.0}
    stats = RescoreStats()
    stats.add((61.0, False, False), row)
    stats.add((59.0, False, False), row | {"score": 60.0})
    assert (stats.fell_below_60, stats.rose_to_60) == (1, 1)


def test_only_sites_whose_score_detail_differs_are_written() -> None:
    features, score = _stored()  # stored with older rules (+3 on grid_node)
    row = rescored_row(features, CFG)
    assert needs_write(score, row, (score["score"], False, False))
    stored_now = json.loads(row["score_json"])  # as stored after the rescore
    assert not needs_write(stored_now, row, (row["score"], row["large_campus"], row["excluded"]))
    reworded = json.loads(row["score_json"])
    reworded["items"][0]["explanation_pl"] = "stary opis"  # older wording, same points
    assert needs_write(reworded, row, (row["score"], row["large_campus"], row["excluded"]))


def test_a_full_rescore_keeps_a_site_outside_the_search_area_hidden() -> None:
    """The planner's exclusion is not a scoring rule, so the features alone would bring the site back."""
    features, _ = _stored()
    stored = json.loads(rescored_row(features, CFG)["score_json"])
    outside = {"key": "outside_aoi", "mode": "exclude", "reason_pl": "poza obszarem", "penalty_points": 0.0}
    stored["exclusions"] = [*stored["exclusions"], outside]  # as `hide_sites_outside_aoi` leaves it
    row = rescored_row(features, CFG, stored)
    assert row["excluded"] is True
    assert json.loads(row["score_json"])["exclusions"][-1] == outside
    again = rescored_row(features, CFG, json.loads(row["score_json"]))
    assert again == row  # a rerun adds it once and has nothing to rewrite
