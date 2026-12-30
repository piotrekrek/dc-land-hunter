import json
from datetime import date

import pytest

from scripts.grid_outlook import Snapshot, rank

TODAY = date(2026, 12, 30)
SITE = {
    "site_id": "A",
    "wkt": "POLYGON ((500000 500000,500200 500000,500200 500300,500000 500300,500000 500000))",
}


def review(*entries, sites=None):
    base = dict(
        project_id="p",
        source_id="order",
        as_of="2026-03-02",
        confidence="verified",
        kind="gpz",
        status="building",
        purpose="load",
        target_year=2028,
        xy=[505100, 500200],
        uncertainty_m=100,
    )
    doc = dict(
        crs="EPSG:2180",
        source_id="synthetic",
        as_of="2026-10-30",
        confidence="verified",
        sites=sites or [SITE],
        revisions=[base | entry for entry in entries],
    )
    return rank(Snapshot.model_validate_json(json.dumps(doc)), TODAY)


def test_touches_radius_from_edge_and_no_geometry_leaks():
    result = review({})
    best = result["ranked"][0]["best"]
    assert best["distance_m"] == 4900 and best["upper_distance_m"] == 5000
    assert best["confidence"] == "estimated" and "xy" not in result["projects"][0]
    assert "wkt" not in json.dumps(result)
    assert review(dict(uncertainty_m=101))["unranked"][0]["check_location"] == ["p"]
    assert review(dict(kind="pse", xy=[520000, 500200]))["ranked"]


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"status": "operating"}, "operating"),
        ({"status": "delayed"}, "delayed"),
        ({"purpose": "generation"}, "load_unconfirmed"),
        ({"purpose": "storage"}, "load_unconfirmed"),
        ({"confidence": "missing"}, "missing_evidence"),
        ({"as_of": "2025-12-29"}, "stale"),
        ({"xy": None}, "unresolved_location"),
        ({"uncertainty_m": None}, "unresolved_location"),
        ({"target_year": None}, "undated_target"),
        ({"target_year": 2025}, "past_target"),
        ({"target_year": 2037}, "beyond_horizon"),
    ],
)
def test_review_only(change, reason):
    report = review(change)
    assert report["projects"][0]["review_reason"] == reason
    assert not report["ranked"] and len(report["unranked"]) == 1


def test_newer_cancellation_wins_even_with_later_future_revision():
    result = review(dict(status="cancelled", as_of="2026-12-01"), {}, dict(as_of="2027-01-01"))
    assert not result["ranked"] and result["projects"][0]["review_reason"] == "cancelled"


def test_one_rank_per_site_horizons_and_ties():
    other = dict(project_id="q", status="permitted")
    assert review({}, other) == review(other, {})
    row = review({}, other)["ranked"][0]
    assert row["best"]["project_id"] == "p" and row["alternatives"] == ["q"]
    assert [
        review({"target_year": year})["ranked"][0]["best"]["horizon_years"]
        for year in (2028, 2029, 2031, 2032, 2036)
    ] == [2, 5, 5, 10, 10]


def test_reject_ambiguous_evidence_or_invalid_site():
    with pytest.raises(ValueError, match="duplicate project"):
        review({}, {})
    with pytest.raises(ValueError, match="Duplicate site"):
        review({}, sites=[SITE, SITE])
    with pytest.raises(ValueError, match="polygon"):
        review({}, sites=[SITE | {"wkt": "POINT (20 52)"}])


def test_revision_history_reports_changed_facts_without_dates_only_future_or_coordinates():
    result = review(
        dict(status="cancelled", as_of="2027-01-01"),
        dict(as_of="2026-06-01", source_id="refresh"),
        dict(as_of="2026-10-01", status="delayed", target_year=None, xy=None),
        {},
    )
    assert result["ranked"] == []
    (change,) = result["changes"]
    assert change["previous_source_id"] == "refresh"
    assert change["changes"] == {"status": ["building", "delayed"], "target_year": [2028, None]}
    assert change["location_changed"] is True
    assert "505100" not in json.dumps(result)
