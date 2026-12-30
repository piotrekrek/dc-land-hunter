"""Reference inventory and coordinate checks, independent of synthetic scoring tests."""

from __future__ import annotations

import re
from pathlib import Path

import yaml

GOLDEN = Path(__file__).parents[1] / "golden" / "sites.yaml"
REFERENCE = GOLDEN.with_name("reference_projects.yaml")
PARCEL_ID = re.compile(r"\d{6}_\d\.\d{4}\.\d+(/\d+)?")


def test_golden_set_matches_brief() -> None:
    sites = yaml.safe_load(GOLDEN.read_text(encoding="utf-8"))["sites"]
    by_expect: dict[str, set[str]] = {}
    for s in sites:
        by_expect.setdefault(s["expect"], set()).add(s["name"])
    assert len(by_expect["not_excluded_top20pct"]) == 4
    assert by_expect["area_review"] == {"Data4 Jawczyce", "Atman Duchnice", "Switch Mory"}


def test_unverified_coordinates_stay_empty() -> None:
    """Coordinates may only be filled once verified on Geoportal. Candidates live in their own field."""
    for s in yaml.safe_load(GOLDEN.read_text(encoding="utf-8"))["sites"]:
        if "candidate" in s:
            assert s["candidate"]["source"].startswith("https://"), s["name"]
            assert 14.0 < s["candidate"]["lon"] < 24.2 and 49.0 < s["candidate"]["lat"] < 54.9, s["name"]
        if not s["verified_on_geoportal"]:
            assert s["lon"] is None and s["lat"] is None, s["name"]
        else:
            assert 14.0 < s["lon"] < 24.2 and 49.0 < s["lat"] < 54.9, s["name"]
            assert s["sources"], f"{s['name']}: cite where the location comes from"


def test_reference_projects_are_well_formed() -> None:
    """Every reference project names real-looking EGiB parcels once, a known status and a source."""
    projects = yaml.safe_load(REFERENCE.read_text(encoding="utf-8"))["projects"]
    statuses = {"operating", "under_construction", "permitted", "permit_filed", "blocked", "unclear"}
    parcels = [p for s in projects for p in s["parcels"]]
    assert len(parcels) == len(set(parcels))
    for s in projects:
        assert s["status"] in statuses, s["name"]
        assert s["source"].startswith("https://"), s["name"]
        assert s["parcels"] and all(PARCEL_ID.fullmatch(p) for p in s["parcels"]), s["name"]
        assert (s["lat"] is None) == (s["lon"] is None), s["name"]
        if s["lat"] is not None:
            assert 14.0 < s["lon"] < 24.2 and 49.0 < s["lat"] < 54.9, s["name"]
