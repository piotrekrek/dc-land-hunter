"""B2: distance to the second-nearest operator GPZ (backup feed), informational only."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime

import pytest
from shapely.geometry import LineString, Point

from dclh_pipeline.config import load_scoring
from dclh_pipeline.model.features import (
    Line,
    SiteLayers,
    Substation,
    build_grid_index,
    build_site_features,
    grid_facts,
)
from dclh_pipeline.model.grid import StationClass, SubstationClass
from dclh_pipeline.model.provenance import Confidence
from dclh_pipeline.model.sites import Site
from dclh_pipeline.rtb_facts import facts_table
from dclh_pipeline.scoring import score_site

CFG = load_scoring()
AS_OF = datetime(2026, 12, 1, tzinfo=UTC)
SITE = Point(0, 0).buffer(10)
LINE = Line(1, 110_000, LineString([(0, 500), (5_000, 500)]))


def _gpz(osm_id: int, x: float, cls: StationClass = StationClass.OPERATOR_GPZ) -> Substation:
    return Substation(osm_id, SubstationClass.GPZ_110_SN, (110_000, 15_000), Point(x, 0), station_class=cls)


def _second(*subs: Substation) -> float | None:
    grid = build_grid_index(subs, [LINE], as_of=AS_OF)
    fact = grid_facts(SITE, grid, CFG)["dist_second_gpz_km"]
    if fact is None:
        return None
    assert (fact.source_id, fact.as_of, fact.confidence) == ("osm_power", AS_OF, Confidence.ESTIMATED)
    return float(fact.value)  # type: ignore[arg-type]


def test_two_operator_gpz_give_the_distance_to_the_farther_one() -> None:
    assert _second(_gpz(1, 2_000), _gpz(2, 30_000)) == pytest.approx(29.99, abs=0.02)


def test_the_second_is_found_far_beyond_the_first_search_radius() -> None:
    assert _second(_gpz(1, 1_000), _gpz(2, 120_000)) == pytest.approx(119.99, abs=0.02)


def test_one_operator_gpz_only_leaves_the_second_missing() -> None:
    assert _second(_gpz(1, 2_000)) is None


def test_generator_and_unknown_stations_are_not_a_second_operator_gpz() -> None:
    subs = (_gpz(1, 2_000), _gpz(2, 3_000, StationClass.GENERATOR), _gpz(3, 4_000, StationClass.UNKNOWN))
    assert _second(*subs) is None
    assert _second(*subs, _gpz(4, 40_000)) == pytest.approx(39.99, abs=0.02)


def test_the_same_station_mapped_twice_is_not_a_second_gpz() -> None:
    assert _second(_gpz(1, 2_000), _gpz(2, 2_150)) is None
    assert _second(_gpz(1, 2_000), _gpz(2, 2_150), _gpz(3, 25_000)) == pytest.approx(24.99, abs=0.02)


def test_no_operator_gpz_or_no_grid_layer_leaves_it_missing() -> None:
    assert _second() is None
    site = Site("s1", None, ("p1",), SITE, 1.0, 1.0, 6.0, False)
    assert build_site_features(site, SiteLayers(), CFG).dist_second_gpz_km is None
    grid = build_grid_index([_gpz(1, 2_000), _gpz(2, 30_000)], [LINE], as_of=AS_OF)
    assert build_site_features(site, SiteLayers(grid=grid), CFG).dist_second_gpz_km is not None


def test_it_does_not_change_the_score() -> None:
    grid = build_grid_index([_gpz(1, 2_000), _gpz(2, 30_000)], [LINE], as_of=AS_OF)
    site = Site("s1", None, ("p1",), SITE, 1.0, 1.0, 6.0, False)
    with_fact = build_site_features(site, SiteLayers(grid=grid), CFG)
    assert with_fact.dist_second_gpz_km is not None
    a, b = score_site(with_fact, CFG), score_site(replace(with_fact, dist_second_gpz_km=None), CFG)
    assert (a.score, a.upside_score, a.completeness) == (b.score, b.upside_score, b.completeness)


def test_it_is_a_row_of_the_rtb_facts_table() -> None:
    fact = {
        "value": 29.987,
        "source_id": "osm_power",
        "as_of": "2026-12-01T00:00:00+00:00",
        "confidence": "estimated",
    }
    rows = {r.key: r for r in facts_table({"features": {"dist_second_gpz_km": fact}})}
    row = rows["dist_second_gpz_km"]
    assert (row.value, row.unit, row.source_id, row.confidence) == (29.987, "km", "osm_power", "estimated")
    missing = {r.key: r for r in facts_table({})}["dist_second_gpz_km"]
    assert (missing.value, missing.source_id, missing.confidence) == (None, "osm_power", "missing")
