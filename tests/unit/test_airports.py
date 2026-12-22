"""Nearest passenger airport: configured list, straight-line km in EPSG:2180, shown but never scored."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest
from pyproj import Transformer
from shapely.geometry import Point, box

from dclh_api.mcp.search import airport_line
from dclh_pipeline.airport_backfill import airport_patch
from dclh_pipeline.config import ScoringConfig, load_scoring
from dclh_pipeline.model.features import SiteLayers, airport_facts, build_site_features
from dclh_pipeline.model.provenance import Confidence
from dclh_pipeline.model.sites import Site
from dclh_pipeline.rtb_facts import facts_table
from dclh_pipeline.scoring.engine import score_site
from dclh_pipeline.scoring.rating import to_jsonable
from dclh_pipeline.sources.airports import airport_layer

CFG: ScoringConfig = load_scoring()
LAYER = airport_layer(CFG.connectivity)
_to_2180 = Transformer.from_crs(4326, 2180, always_xy=True)


def _at(lat: float, lon: float, size: float = 300.0) -> box:
    x, y = _to_2180.transform(lon, lat)
    return box(x, y, x + size, y + size)


def test_the_list_covers_the_scheduled_airports_in_and_near_the_aoi() -> None:
    codes = {a.iata for a in CFG.connectivity.airports}
    assert {"WAW", "WMI", "KRK", "KTW", "WRO", "POZ", "GDN", "SZZ", "BZG", "LCJ", "IEG", "RDO"} <= codes
    assert len(codes) == len(CFG.connectivity.airports)  # no airport twice
    for a in CFG.connectivity.airports:  # every point inside Poland's bounding box
        assert 49.0 < a.lat < 54.9 and 14.1 < a.lon < 24.2, a.iata


def test_katowice_centre_is_about_24_km_from_ktw() -> None:
    facts = airport_facts(_at(50.2649, 19.0238), LAYER)
    km, name = facts["dist_airport_km"], facts["airport_name"]
    assert name is not None and name.value == "Katowice (KTW)"
    assert km is not None and km.value == pytest.approx(24.0, abs=1.5)
    assert (km.source_id, km.confidence) == ("airports", Confidence.ESTIMATED)
    assert km.as_of == datetime(2026, 12, 16, tzinfo=UTC)


def test_a_site_on_the_airport_is_zero_km() -> None:
    a = next(a for a in CFG.connectivity.airports if a.iata == "POZ")
    x, y = _to_2180.transform(a.lon, a.lat)
    km = airport_facts(Point(x, y).buffer(200), LAYER)["dist_airport_km"]
    assert km is not None and km.value == 0.0


def test_no_list_means_missing_never_zero() -> None:
    empty = CFG.connectivity.model_copy(update={"airports": []})
    assert airport_layer(empty) is None
    assert airport_facts(box(0, 0, 10, 10), None) == {"dist_airport_km": None, "airport_name": None}


def test_the_airport_is_a_feature_and_changes_no_score() -> None:
    geom = _at(51.75, 19.0, 400)
    site = Site("t", None, ("p1",), geom, 12.0, 0.8, 72.0, needs_split_suggestion=False)
    with_airports = build_site_features(site, SiteLayers(airports=LAYER), CFG)
    without = build_site_features(site, SiteLayers(), CFG)
    assert with_airports.airport_name is not None and with_airports.airport_name.value == "Łódź (LCJ)"
    assert without.dist_airport_km is None and without.airport_name is None
    a, b = score_site(with_airports, CFG), score_site(without, CFG)
    assert (a.score, a.upside_score, a.completeness) == (b.score, b.upside_score, b.completeness)


def test_the_facts_table_lists_the_airport() -> None:
    facts = to_jsonable(airport_facts(_at(50.2649, 19.0238), LAYER))
    rows = {r.key: r for r in facts_table({"features": facts})}
    assert rows["airport_name"].value == "Katowice (KTW)"
    assert rows["dist_airport_km"].unit == "km" and rows["dist_airport_km"].confidence == "estimated"
    missing = {r.key: r for r in facts_table({})}
    assert (
        missing["dist_airport_km"].confidence == "missing"
        and missing["dist_airport_km"].source_id == "airports"
    )


def test_the_mcp_line_reads_in_polish() -> None:
    def features(km: float) -> dict[str, dict[str, object]]:
        return {"dist_airport_km": {"value": km}, "airport_name": {"value": "Katowice (KTW)"}}

    assert airport_line(features(24.2)) == "Lotnisko Katowice (KTW): 24 km"
    assert airport_line(features(2.34)) == "Lotnisko Katowice (KTW): 2,3 km"
    assert airport_line({}) is None and airport_line(None) is None


def test_the_backfill_writes_a_site_once() -> None:
    assert LAYER is not None
    geom = _at(50.2649, 19.0238)
    first = airport_patch({"area_ha": {"value": 12.0}}, geom, LAYER)
    assert set(first) == {"dist_airport_km", "airport_name"}
    stored = json.loads(json.dumps({"area_ha": {"value": 12.0}} | first))  # as it comes back from jsonb
    assert airport_patch(stored, geom, LAYER) == {}  # a rerun writes nothing
    assert airport_patch(None, geom, LAYER) == first
