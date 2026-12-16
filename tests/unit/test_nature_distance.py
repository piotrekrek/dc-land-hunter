"""TAK 4.4: distance to the nearest Natura 2000 area, reserve, national and landscape park (informational)."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime

import geopandas as gpd
import pytest
from shapely.geometry import Point, box

from dclh_pipeline.config import load_scoring
from dclh_pipeline.model.features import (
    NatureDistanceLayer,
    SiteLayers,
    build_site_features,
    nature_distance_facts,
)
from dclh_pipeline.model.provenance import Confidence
from dclh_pipeline.model.sites import Site
from dclh_pipeline.nature_backfill import site_nature_json
from dclh_pipeline.rtb_facts import facts_table
from dclh_pipeline.scoring import score_site
from dclh_pipeline.sources.gdos import NATURE_DISTANCE_KINDS, nature_distance_layer

CFG = load_scoring()
AS_OF = datetime(2026, 10, 14, tzinfo=UTC)
# A square "country" 0..100 km, so the border is 50 km from a site in the middle.
COUNTRY = box(0, 0, 100_000, 100_000)
SITE = Point(50_000, 50_000).buffer(100)  # edge 100 m from the centre


def _area(kind: str, x: float, name: str = "obszar") -> dict[str, object]:
    """A 1 km square whose west edge lies `x` metres east of the centre."""
    return {"kind": kind, "name": name, "code": "PL", "geometry": box(50_000 + x, 49_500, 51_000 + x, 50_500)}


def _layer(*areas: dict[str, object]) -> NatureDistanceLayer:
    table = gpd.GeoDataFrame(list(areas), geometry="geometry", crs="EPSG:2180")
    return nature_distance_layer(table, [COUNTRY], AS_OF)


def _km(facts: dict[str, object], key: str) -> float | None:
    fact = facts[key]
    if fact is None:
        return None
    assert (fact.source_id, fact.as_of, fact.confidence) == ("gdos", AS_OF, Confidence.VERIFIED)  # type: ignore[attr-defined]
    return float(fact.value)  # type: ignore[attr-defined]


def test_each_kind_gets_the_distance_to_its_nearest_area_in_km() -> None:
    layer = _layer(
        _area("natura2000_soo", 5_100),
        _area("natura2000_oso", 2_100),  # the nearer Natura 2000 area of either directive wins
        _area("reserve", 10_100),
        _area("national_park", 20_100),
        _area("landscape_park", 30_100),
        _area("ochk", 100),  # OChK is not a landscape park
    )
    facts = nature_distance_facts(SITE, layer)
    assert set(facts) == set(NATURE_DISTANCE_KINDS)
    assert _km(facts, "dist_natura2000_km") == pytest.approx(2.0, abs=0.01)
    assert _km(facts, "dist_nature_reserve_km") == pytest.approx(10.0, abs=0.01)
    assert _km(facts, "dist_national_park_km") == pytest.approx(20.0, abs=0.01)
    assert _km(facts, "dist_landscape_park_km") == pytest.approx(30.0, abs=0.01)


def test_a_site_inside_or_touching_an_area_gets_zero() -> None:
    facts = nature_distance_facts(SITE, _layer(_area("reserve", -600)))
    assert _km(facts, "dist_nature_reserve_km") == 0.0


def test_a_landscape_park_buffer_zone_is_not_the_park() -> None:
    layer = _layer(_area("landscape_park", 100, "Park X - otulina"), _area("landscape_park", 8_100, "Park X"))
    assert _km(nature_distance_facts(SITE, layer), "dist_landscape_park_km") == pytest.approx(8.0, abs=0.01)


def test_an_area_farther_than_the_border_is_missing_because_one_abroad_may_be_nearer() -> None:
    # The border (the country's outline, not its polygon) is 50 km away: 40 km is known, 60 km may hide a
    # nearer area across the border.
    layer = _layer(_area("reserve", 40_100), _area("national_park", 60_100))
    facts = nature_distance_facts(SITE, layer)
    assert _km(facts, "dist_nature_reserve_km") == pytest.approx(40.0, abs=0.01)
    assert facts["dist_national_park_km"] is None


def test_no_area_of_a_kind_or_no_layer_leaves_it_missing() -> None:
    facts = nature_distance_facts(SITE, _layer(_area("reserve", 1_100)))
    assert facts["dist_natura2000_km"] is None
    assert nature_distance_facts(SITE, None) == {}


def test_site_features_carry_them_and_the_score_does_not_move() -> None:
    site = Site("s1", None, ("p1",), SITE, 1.0, 1.0, 6.0, False)
    assert build_site_features(site, SiteLayers(), CFG).dist_natura2000_km is None
    layer = _layer(_area("natura2000_soo", 1_100), _area("landscape_park", 3_100))
    with_facts = build_site_features(site, SiteLayers(nature=layer), CFG)
    assert with_facts.dist_natura2000_km is not None and with_facts.dist_landscape_park_km is not None
    without = replace(with_facts, dist_natura2000_km=None, dist_landscape_park_km=None)
    a, b = score_site(with_facts, CFG), score_site(without, CFG)
    assert (a.score, a.upside_score, a.completeness) == (b.score, b.upside_score, b.completeness)


def test_the_backfill_stores_all_four_keys_with_null_for_missing() -> None:
    stored = site_nature_json(SITE, _layer(_area("reserve", 1_100)))
    assert set(stored) == set(NATURE_DISTANCE_KINDS)
    assert stored["dist_natura2000_km"] is None
    assert stored["dist_nature_reserve_km"]["source_id"] == "gdos"
    assert stored["dist_nature_reserve_km"]["as_of"] == AS_OF.isoformat()
    assert stored["dist_nature_reserve_km"]["confidence"] == "verified"


def test_they_are_rows_of_the_rtb_facts_table() -> None:
    fact = {"value": 2.5, "source_id": "gdos", "as_of": AS_OF.isoformat(), "confidence": "verified"}
    rows = {r.key: r for r in facts_table({"features": {"dist_natura2000_km": fact}})}
    row = rows["dist_natura2000_km"]
    assert (row.label_pl, row.value, row.unit) == ("Odległość do obszaru Natura 2000", 2.5, "km")
    missing = rows["dist_national_park_km"]
    assert (missing.value, missing.source_id, missing.confidence) == (None, "gdos", "missing")


def test_mcp_lists_them_in_polish_and_leaves_out_a_missing_one() -> None:
    from dclh_api.mcp.tools_read import context_pl

    fact = {"value": 0.0, "source_id": "gdos", "as_of": AS_OF.isoformat(), "confidence": "verified"}
    lines = context_pl({"dist_natura2000_km": fact, "dist_landscape_park_km": {**fact, "value": 12.34}})
    assert lines == ["Natura 2000: 0 km", "Park krajobrazowy: 12,3 km"]
    assert context_pl({"dist_national_park_km": None}) == []
