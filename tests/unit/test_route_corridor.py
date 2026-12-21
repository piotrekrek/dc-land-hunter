"""Cable route proxy (C5, `route_corridor`): shares and crossings on synthetic geometries, the card text."""

from __future__ import annotations

import math
from pathlib import Path

import osmium
import pytest
from osmium.osm.mutable import Node, Way
from shapely.geometry import LineString, Point, box

from dclh_pipeline.config import Route, load_scoring
from dclh_pipeline.model.features import (
    GeomIndex,
    RouteLayers,
    Substation,
    build_grid_index,
    route_corridor_fact,
)
from dclh_pipeline.model.grid import StationClass, SubstationClass
from dclh_pipeline.model.provenance import Confidence
from dclh_pipeline.rtb import PowerEvidence, propose_rag
from dclh_pipeline.sources.osm_route import MOTORWAY, RIVER, read_route_lines

SITE = box(0, 0, 100, 100)  # its east edge is x = 100; the route runs east along y = 50
CFG = Route(corridor_m=200, max_km=30)  # a corridor 200 m wide: y from -50 to 150


def _idx(*geoms):  # type: ignore[no-untyped-def]
    return GeomIndex(geoms)


def _layers(**kw) -> RouteLayers:  # type: ignore[no-untyped-def]
    return RouteLayers("osm_power", None, Confidence.ESTIMATED, **kw)


def _station(osm_id: int, cls: SubstationClass, x: float, name: str | None = None) -> Substation:
    return Substation(
        osm_id,
        cls,
        (110_000,) if cls is SubstationClass.GPZ_110_SN else (400_000,),
        Point(x, 50),
        name=name,
        station_class=StationClass.OPERATOR_GPZ
        if cls is SubstationClass.GPZ_110_SN
        else StationClass.UNKNOWN,
    )


def _grid(gpz_x: float | None = 2_100, node_x: float | None = None):  # type: ignore[no-untyped-def]
    subs = []
    if gpz_x is not None:
        subs.append(_station(1, SubstationClass.GPZ_110_SN, gpz_x, "Poznań Wschód"))
    if node_x is not None:
        subs.append(_station(2, SubstationClass.NODE_220_400, node_x))
    return build_grid_index(subs, [])


def _gpz(layers: RouteLayers | None, **kw):  # type: ignore[no-untyped-def]
    fact = route_corridor_fact(SITE, layers, _grid(**kw), CFG)
    assert fact is not None
    return fact.value["gpz"]


# The route is 2,000 m long (x 100 to 2,100), so the corridor is 2,000 × 200 = 400,000 m².


def test_each_share_is_the_covered_part_of_the_corridor() -> None:
    layers = _layers(
        built_up=_idx(box(500, -50, 700, 150)),  # a full 200 m strip across: 40,000 m² = 10%
        forest=_idx(
            box(1_000, 50, 1_500, 500)
        ),  # the northern half of the corridor for 500 m: 50,000 = 12.5%
        protected=_idx(box(1_900, -1_000, 3_000, 1_000)),  # the last 200 m of the route: 40,000 = 10%
    )
    entry = _gpz(layers)
    assert entry["built_up_pct"] == pytest.approx(10.0)
    assert entry["forest_pct"] == pytest.approx(12.5)
    assert entry["protected_pct"] == pytest.approx(10.0)
    assert entry["measured"] is True and entry["km"] == pytest.approx(2.0)


def test_areas_outside_the_corridor_and_overlaps_count_correctly() -> None:
    layers = _layers(
        built_up=_idx(box(500, 160, 900, 400), box(0, -400, 400, -60)),  # beside the corridor, not in it
        forest=_idx(box(500, -50, 700, 150), box(600, -50, 800, 150)),  # overlapping: the union is 300 m long
        protected=_idx(),
    )
    entry = _gpz(layers)
    assert entry["built_up_pct"] == 0.0
    assert entry["forest_pct"] == pytest.approx(15.0)  # 60,000 / 400,000
    assert entry["protected_pct"] == 0.0  # a loaded layer with nothing near is a real zero


def test_a_polygon_covering_the_whole_corridor_is_100_percent() -> None:
    assert _gpz(_layers(forest=_idx(box(-100, -1_000, 5_000, 1_000))))["forest_pct"] == pytest.approx(100.0)


def test_crossings_of_rail_motorway_and_river_are_counted_on_the_route() -> None:
    layers = _layers(
        rail=_idx(LineString([(300, -500), (300, 500)])),
        motorway=_idx(LineString([(800, -500), (800, 500)]), LineString([(1_500, -500), (1_500, 500)])),
        river=_idx(
            LineString([(1_200, -500), (1_200, 500)]),  # crosses
            LineString([(1_300, 200), (1_300, 900)]),  # runs beside the route, never reaches it
        ),
    )
    entry = _gpz(layers)
    assert (entry["rail"], entry["motorway"], entry["river"]) == (1, 2, 1)


def test_the_two_carriageways_of_a_motorway_are_one_crossing() -> None:
    carriageways = _idx(LineString([(800, -500), (800, 500)]), LineString([(850, -500), (850, 500)]))
    assert _gpz(_layers(motorway=carriageways))["motorway"] == 1
    far_apart = _idx(LineString([(800, -500), (800, 500)]), LineString([(1_000, -500), (1_000, 500)]))
    assert _gpz(_layers(motorway=far_apart))["motorway"] == 2


def test_a_river_that_bends_back_across_the_route_counts_each_crossing() -> None:
    meander = LineString([(700, -300), (700, 300), (1_100, 300), (1_100, -300)])  # across, back, 400 m apart
    assert _gpz(_layers(river=_idx(meander)))["river"] == 2


def test_a_loaded_line_layer_with_no_crossing_is_zero_and_a_missing_layer_is_none() -> None:
    entry = _gpz(_layers(rail=_idx(LineString([(300, 500), (300, 900)]))))
    assert entry["rail"] == 0
    assert entry["motorway"] is None and entry["river"] is None
    assert entry["built_up_pct"] is None and entry["forest_pct"] is None and entry["protected_pct"] is None


def test_the_fact_carries_its_provenance_and_names_the_gpz() -> None:
    fact = route_corridor_fact(SITE, _layers(), _grid(node_x=21_100), CFG)
    assert fact is not None
    assert (fact.source_id, fact.confidence) == ("osm_power", Confidence.ESTIMATED)
    assert fact.value["corridor_m"] == 200
    assert fact.value["gpz"]["name"] == "Poznań Wschód" and fact.value["gpz"]["osm_id"] == 1
    node = fact.value["node"]
    assert node["osm_id"] == 2 and node["name"] is None and node["km"] == pytest.approx(21.0)


def test_a_route_longer_than_the_limit_gets_its_length_only() -> None:
    fact = route_corridor_fact(SITE, _layers(forest=_idx(box(0, -9_000, 99_000, 9_000))), _grid(40_100), CFG)
    assert fact is not None
    far = fact.value["gpz"]
    assert far["km"] == pytest.approx(40.0) and far["measured"] is False
    assert far["forest_pct"] is None and far["rail"] is None


def test_a_gpz_on_the_site_needs_no_route() -> None:
    fact = route_corridor_fact(SITE, _layers(forest=_idx(SITE), rail=_idx()), _grid(gpz_x=50), CFG)
    assert fact is not None
    entry = fact.value["gpz"]
    assert entry["km"] == 0.0 and entry["measured"] is True
    assert entry["forest_pct"] == 0.0 and entry["rail"] == 0 and entry["river"] is None


def test_missing_layers_grid_or_targets_make_the_fact_missing() -> None:
    assert route_corridor_fact(SITE, None, _grid(), CFG) is None
    assert route_corridor_fact(SITE, _layers(), None, CFG) is None
    assert route_corridor_fact(SITE, _layers(), _grid(gpz_x=None), CFG) is None
    only_node = route_corridor_fact(SITE, _layers(), _grid(gpz_x=None, node_x=5_100), CFG)
    assert only_node is not None and only_node.value["gpz"] is None and only_node.value["node"] is not None


def test_the_corridor_width_is_configurable() -> None:
    layers = _layers(forest=_idx(box(500, -50, 700, 150)))
    wide = route_corridor_fact(SITE, layers, _grid(), Route(corridor_m=300, max_km=30))
    assert wide is not None  # 200 m of a 2,000 × 300 corridor
    assert wide.value["gpz"]["forest_pct"] == pytest.approx(100 * 200 * 200 / (2_000 * 300), abs=0.1)


def test_the_route_fact_moves_no_score() -> None:
    from dclh_pipeline.model.features import SiteLayers, build_site_features
    from dclh_pipeline.model.sites import Site
    from dclh_pipeline.scoring.engine import score_site

    cfg = load_scoring()
    site = Site("s1", None, ("p1",), SITE, 12.0, 0.9, 72.0, False)
    with_route = build_site_features(site, SiteLayers(grid=_grid(), route=_layers(forest=_idx(SITE))), cfg)
    without = build_site_features(site, SiteLayers(grid=_grid()), cfg)
    assert with_route.route_corridor is not None and without.route_corridor is None
    assert score_site(with_route, cfg).score == score_site(without, cfg).score


def test_built_up_land_and_forest_are_measured_over_the_covered_part_of_the_corridor() -> None:
    # BDOT10k covers the powiat only: x up to 1,100 (the first half of the 2,000 m route, 200,000 of 400,000 m²).
    layers = _layers(
        built_up=_idx(box(100, -50, 300, 150)),  # 40,000 m² inside the covered part = 20% of it
        forest=_idx(box(1_500, -50, 1_700, 150)),  # outside the coverage: its data is not there, so 0%
        protected=_idx(box(1_100, -50, 2_100, 150)),  # GDOŚ covers the country: 200,000 / 400,000 = 50%
        coverage=box(-1_000, -1_000, 1_100, 1_000),
    )
    entry = _gpz(layers)
    assert entry["covered_pct"] == pytest.approx(50.0)
    assert entry["built_up_pct"] == pytest.approx(20.0)
    assert entry["forest_pct"] == 0.0
    assert entry["protected_pct"] == pytest.approx(50.0)


def test_the_whole_corridor_is_covered_when_the_powiat_holds_it() -> None:
    entry = _gpz(_layers(forest=_idx(), coverage=box(-1_000, -1_000, 5_000, 1_000)))
    assert entry["covered_pct"] == 100.0


# --- the card text ---------------------------------------------------------------------------------------------


def _fact(value: object) -> dict[str, object]:
    return {"value": value, "source_id": "osm_power", "as_of": "2026-12-01", "confidence": "estimated"}


def _entry(**kw: object) -> dict[str, object]:
    base = {
        "osm_id": 1,
        "name": "Poznań Wschód",
        "km": 2.34,
        "measured": True,
        "covered_pct": 100.0,
        "built_up_pct": 12.4,
        "protected_pct": 0.0,
        "forest_pct": 0.4,
        "rail": 0,
        "motorway": 1,
        "river": 2,
    }
    return {**base, **kw}


def _notes(features: dict[str, object]) -> list[str]:
    detail = {"score": {}, "features": features}
    power = next(w for w in propose_rag(detail, PowerEvidence(), load_scoring()) if w.key == "power")
    return [
        r.text_pl for r in power.reasons if "Trasa kabla" in r.text_pl and "Do weryfikacji" not in r.text_pl
    ]


def test_the_card_line_names_shares_and_crossings_in_polish() -> None:
    value = {"corridor_m": 200.0, "gpz": _entry(), "node": _entry(name=None, km=21.0, built_up_pct=3.0)}
    gpz, node = _notes({"route_corridor": _fact(value)})
    assert gpz == (
        "Trasa kabla do GPZ „Poznań Wschód” (2,3 km w linii prostej), w korytarzu 200 m: "
        "12% zabudowy; 0% obszarów chronionych; <1% lasu; przecina autostradę, rzekę (2×). Szacunek z BDOT10k, OSM i GDOŚ."
    )
    assert node.startswith(
        "Trasa kabla do węzła PSE 220/400 kV (21 km w linii prostej), w korytarzu 200 m: 3% zabudowy"
    )


def test_the_card_line_says_how_much_of_the_corridor_the_forest_and_built_up_data_cover() -> None:
    (line,) = _notes(
        {"route_corridor": _fact({"corridor_m": 200, "gpz": _entry(covered_pct=62.4), "node": None})}
    )
    assert "w korytarzu 200 m (zabudowa i las: dane dla 62% korytarza, w powiecie lokalizacji):" in line


def test_the_card_line_says_when_nothing_is_crossed_or_known() -> None:
    clear = _entry(motorway=0, river=0)
    (line,) = _notes({"route_corridor": _fact({"corridor_m": 200, "gpz": clear, "node": None})})
    assert "bez przecięć kolei, autostrad i rzek" in line
    partial = _entry(
        built_up_pct=None, protected_pct=None, forest_pct=None, rail=None, motorway=None, river=None
    )
    (line,) = _notes({"route_corridor": _fact({"corridor_m": 200, "gpz": partial, "node": None})})
    assert line.startswith(
        "Trasa kabla do GPZ „Poznań Wschód” (2,3 km w linii prostej): brak danych o korytarzu."
    )
    long = _entry(km=41.0, measured=False)
    (line,) = _notes({"route_corridor": _fact({"corridor_m": 200, "gpz": long, "node": None})})
    assert "za długa, by ocenić korytarz" in line


def test_the_card_says_brak_danych_when_the_fact_is_missing_and_moves_no_status() -> None:
    (line,) = _notes({})
    assert "brak danych" in line
    with_route = {"route_corridor": _fact({"corridor_m": 200, "gpz": _entry(), "node": None})}
    detail_a, detail_b = {"score": {}, "features": with_route}, {"score": {}, "features": {}}
    cfg = load_scoring()
    status = lambda d: next(w for w in propose_rag(d, PowerEvidence(), cfg) if w.key == "power").status  # noqa: E731
    assert status(detail_a) == status(detail_b)


# --- the OSM readers -------------------------------------------------------------------------------------------

LAT = 52.40
M_PER_DEG_LAT = 111_320.0
M_PER_DEG_LON = M_PER_DEG_LAT * math.cos(math.radians(LAT))


def _loc(x_m: float, y_m: float) -> tuple[float, float]:
    return (16.90 + x_m / M_PER_DEG_LON, LAT + y_m / M_PER_DEG_LAT)


def _write_pbf(path: Path) -> Path:
    nodes: list[Node] = []
    ways: list[Way] = []
    counter = [0]

    def way(points: list[tuple[float, float]], tags: dict[str, str]) -> None:
        refs = []
        for x, y in points:
            counter[0] += 1
            nodes.append(Node(id=counter[0], location=_loc(x, y)))
            refs.append(counter[0])
        ways.append(Way(id=1_000 + len(ways), nodes=refs, tags=tags))

    way([(0, 2_000), (3_000, 2_000)], {"highway": "motorway"})
    way([(0, 2_100), (3_000, 2_100)], {"highway": "motorway_link"})  # not counted
    way([(0, 2_200), (3_000, 2_200)], {"highway": "primary"})  # not counted
    way([(0, 3_000), (3_000, 3_000)], {"waterway": "river"})
    way([(0, 3_100), (3_000, 3_100)], {"waterway": "canal"})
    way([(0, 3_200), (3_000, 3_200)], {"waterway": "stream"})  # not counted
    with osmium.SimpleWriter(str(path)) as writer:
        for node in nodes:
            writer.add_node(node)
        for w in ways:
            writer.add_way(w)
    return path


def test_the_reader_keeps_motorways_and_rivers_only(tmp_path: Path) -> None:
    lines = read_route_lines(_write_pbf(tmp_path / "mini.osm.pbf"))
    assert len(lines[MOTORWAY]) == 1 and len(lines[RIVER]) == 2  # no link, no primary road, no stream
    assert lines[MOTORWAY].iloc[0].length == pytest.approx(3_000, rel=0.01)


def test_a_station_name_that_carries_its_own_quotes_is_not_quoted_twice() -> None:
    named = _entry(name="Stacja elektroenergetyczna 110/20kV „GPZ Kowary”")
    (line,) = _notes({"route_corridor": _fact({"corridor_m": 200, "gpz": named, "node": None})})
    assert line.startswith("Trasa kabla do GPZ Stacja elektroenergetyczna 110/20kV „GPZ Kowary” (")
