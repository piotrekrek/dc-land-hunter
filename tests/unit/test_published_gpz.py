"""Which GPZ a published MW belongs to (owner's decision 29.12.2026: the nearest station with data, and say
when another one is nearer without data). Names and places are made up."""

from dataclasses import replace

import pytest
from shapely.geometry import Point, box

from dclh_pipeline.config import load_scoring
from dclh_pipeline.model.capacity import build_gpz_capacity_layer
from dclh_pipeline.model.features import (
    SiteLayers,
    Substation,
    build_grid_index,
    build_site_features,
    published_gpz_fact,
    published_headroom_fact,
)
from dclh_pipeline.model.gpz_match import gpz_candidates, station_points
from dclh_pipeline.model.gpz_text import published_gpz_text, station_label
from dclh_pipeline.model.grid import StationClass, SubstationClass
from dclh_pipeline.profiles import features_from_detail
from dclh_pipeline.rtb_facts import facts_table
from dclh_pipeline.scoring.engine import score_site, with_current_wording
from dclh_pipeline.scoring.rating import to_jsonable
from tests.unit.test_capacity_features import _capacity, _site

CFG = load_scoring()
SITE = _site(0, 0)  # 200 m square: its edge is 100 m from the centre


def _sub(osm_id, name, x, cls=StationClass.OPERATOR_GPZ):
    return Substation(
        osm_id=osm_id,
        cls=SubstationClass.GPZ_110_SN,
        name=name,
        operator=None,
        voltages=(110_000, 15_000),
        geom=Point(x, 0),
        station_class=cls,
    )


def _layer(rows, subs, *, at=None, groups=None, manual=None):
    table = _capacity(rows)
    if at is not None:
        table["x_2180"], table["y_2180"] = at, 0.0
    if groups is not None:
        table["group_name"] = groups
    return build_gpz_capacity_layer(
        table, gpz_candidates(subs), stations=station_points(subs), manual=manual
    )[0]


def _fact(rows, subs, **kw):
    layer, grid = _layer(rows, subs, **kw), build_grid_index(subs, [], source_id="osm_power")
    return published_headroom_fact(SITE.geom, layer, CFG), published_gpz_fact(SITE.geom, layer, grid, CFG)


NEAR, FAR = _sub(1, "GPZ Olszyna", 1300), _sub(2, "GPZ Dolina", 3100)


def test_the_nearest_station_with_data_is_used_and_the_nearer_one_is_named():
    mw, gpz = _fact([("energa", "Dolina", 12.0)], [NEAR, FAR], groups=["Wschód"])
    assert mw.value == 12.0
    assert (gpz.value["label"], gpz.value["km"], gpz.value["osm_id"], gpz.value["match"]) == (
        "GPZ Dolina", 3.0, 2, "name",
    )  # fmt: skip
    assert gpz.value["nearer"] | {"as_of": None} == {
        "label": "GPZ Olszyna", "km": 1.2, "osm_id": 1, "source_id": "osm_power", "as_of": None,
    }  # fmt: skip
    assert gpz.source_id == mw.source_id == "energa"
    assert published_gpz_text(gpz.value) == (
        "Dane dotyczą stacji GPZ Dolina (3,0 km od terenu, grupa Wschód). "
        "Bliżej jest GPZ Olszyna (1,2 km), ale nie mamy dla niego danych o mocy."
    )


def test_no_note_when_the_nearest_station_has_data_even_a_zero():
    mw, gpz = _fact([("energa", "Olszyna", 0.0), ("energa", "Dolina", 12.0)], [NEAR, FAR])
    assert mw.value == 0.0
    assert gpz.value["osm_id"] == 1
    assert gpz.value["nearer"] is None


def test_a_nearer_station_listed_without_a_value_counts_as_no_data():
    mw, gpz = _fact([("energa", "Olszyna", None), ("energa", "Dolina", 12.0)], [NEAR, FAR])
    assert mw.value == 12.0
    assert gpz.value["nearer"]["osm_id"] == 1


def test_a_customers_station_nearby_is_not_a_nearer_gpz():
    customer = replace(NEAR, station_class=StationClass.CUSTOMER)
    _, gpz = _fact([("energa", "Dolina", 12.0)], [customer, FAR])
    assert gpz.value["nearer"] is None


def test_a_difference_within_map_error_is_not_nearer():
    _, gpz = _fact([("energa", "Dolina", 12.0)], [replace(NEAR, geom=Point(-3020, 0)), FAR])
    assert gpz.value["nearer"] is None


def test_an_unnamed_nearer_station_is_still_reported():
    _, gpz = _fact([("energa", "Dolina", 12.0)], [replace(NEAR, name=None), FAR])
    assert gpz.value["nearer"]["label"] is None
    assert "Bliżej jest GPZ bez nazwy na mapie (1,2 km)" in published_gpz_text(gpz.value)


@pytest.mark.parametrize(
    ("listed", "osm_name", "match"),
    [
        ("Kiedrowa", "GPZ Kiedowa", "location"),
        ("PDX", "Podlas", "location"),
        ("Podlas*", "Podlas", "location_and_name"),
    ],
)
def test_the_operators_coordinates_find_the_same_station_under_another_name(listed, osm_name, match):
    """The operator's point lies 60 m behind OSM's: the OSM station is nearer to the site, but it is the same."""
    mw, gpz = _fact([("tauron", listed, 10.0)], [_sub(1, osm_name, 1300)], at=1360.0)
    assert mw.value == 10.0
    assert (gpz.value["osm_id"], gpz.value["match"], gpz.value["nearer"]) == (1, match, None)


def test_two_stations_at_the_operators_point_are_not_guessed():
    subs = [_sub(1, "Alfa", 1300), _sub(2, "Beta", 1400)]
    _, gpz = _fact([("tauron", "Gamma", 10.0)], subs, at=1350.0)
    assert gpz.value["osm_id"] is None
    assert gpz.value["nearer"] is None  # one of them is the published station, so no claim is made


def test_a_manual_mapping_also_names_the_station_of_a_located_row():
    subs = [_sub(1, "Alfa", 1300), _sub(2, "Beta", 1400)]
    _, gpz = _fact([("tauron", "Gamma", 10.0)], subs, at=1350.0, manual={"tauron": {"gamma": 2}})
    assert (gpz.value["osm_id"], gpz.value["match"]) == (2, "manual")


def test_one_station_mapped_twice_in_osm_is_not_its_own_nearer_station():
    subs = [_sub(1, "Dolina", 2900), _sub(2, "GPZ Dolina", 3100)]
    layer = _layer([("energa", "Dolina", 12.0)], subs)
    assert layer.covered == {1, 2}


def test_two_sections_with_one_value_are_one_station():
    table = _capacity([("tauron", "Dolina sekcja 1", 6.0), ("tauron", "Dolina* sekcja 2", 6.0)])
    table["x_2180"], table["y_2180"] = [3100.0, 3150.0], 0.0
    layer, _ = build_gpz_capacity_layer(table, gpz_candidates([FAR]))
    assert published_headroom_fact(SITE.geom, layer, CFG).value == 6.0


def test_two_values_for_one_station_are_ambiguous_and_the_next_station_is_used():
    table = _capacity(
        [("tauron", "Olszyna sekcja 1", 6.0), ("tauron", "Olszyna sekcja 2", 9.0), ("tauron", "Dolina", 4.0)]
    )
    table["x_2180"], table["y_2180"] = [1300.0, 1350.0, 3100.0], 0.0
    layer, _ = build_gpz_capacity_layer(table, gpz_candidates([NEAR, FAR]))
    grid = build_grid_index([NEAR, FAR], [])
    assert published_headroom_fact(SITE.geom, layer, CFG).value == 4.0
    assert published_gpz_fact(SITE.geom, layer, grid, CFG).value["nearer"]["osm_id"] == 1


def test_a_tie_does_not_depend_on_the_order_of_the_rows():
    subs = [_sub(1, "Alfa", 1300), _sub(2, "Beta", -1300)]
    rows = [("energa", "Alfa", 9.0), ("energa", "Beta", 5.0)]
    assert _fact(rows, subs)[0].value == _fact(rows[::-1], subs[::-1])[0].value == 5.0


def test_no_published_value_in_reach_gives_no_station():
    assert _fact([("energa", "Dolina", 12.0)], [NEAR, _sub(2, "GPZ Dolina", 9000)]) == (None, None)


@pytest.mark.parametrize(
    ("raw", "label"),
    [
        ("Stacja elektroenergetyczna 110/15kV „SE Kiedowa”", "GPZ Kiedowa"),
        ('Stacja elektroenergetyczna GPZ 110/15kV "Podlas"', "GPZ Podlas"),
        ("Łabowa* sekcja\xa02", "GPZ Łabowa"),
        ("GPZ Gdowo II", "GPZ Gdowo II"),
        ("Sedno", "GPZ Sedno"),  # "se" is only a word of its own
        ("110/15 kV", None),
        ("", None),
        (None, None),
    ],
)
def test_station_label(raw, label):
    assert station_label(raw) == label


def test_the_station_reaches_the_score_text_and_the_annex_and_changes_no_points():
    subs = [NEAR, FAR]
    layers = SiteLayers(
        grid=build_grid_index(subs, [], source_id="osm_power"),
        capacity=_layer([("energa", "Dolina", 12.0)], subs),
    )
    f = build_site_features(SITE, layers, CFG)
    stored = to_jsonable(f)
    assert features_from_detail(stored) == f
    with_station, without = score_site(f, CFG), score_site(replace(f, published_gpz=None), CFG)
    assert (with_station.score, with_station.excluded) == (without.score, without.excluded)
    text = published_gpz_text(f.published_gpz.value)
    item = next(i for i in with_station.items if i.key == "grid_headroom")
    assert item.explanation_pl.endswith(text)
    # A site scored before gets the sentence once, at read time.
    old = to_jsonable(without)["items"]
    once = with_current_wording(old, 5, f.published_gpz.value)
    assert with_current_wording(once, 5, f.published_gpz.value) == once
    assert next(i for i in once if i["key"] == "grid_headroom")["explanation_pl"].endswith(text)
    row = next(r for r in facts_table({"features": stored, "score": {}}) if r.key == "published_gpz")
    assert row.value == text


def test_grid_not_loaded_makes_no_claim_about_a_nearer_station():
    layer = _layer([("energa", "Dolina", 12.0)], [NEAR, FAR])
    assert published_gpz_fact(box(-100, -100, 100, 100), layer, None, CFG).value["nearer"] is None


@pytest.mark.parametrize("points", [[3000.0, 3200.0], [2960.0, 3100.0, 3240.0]])
def test_values_of_one_station_conflict_however_far_apart_the_operator_drew_them(points):
    # Each point is within 150 m of the station, but the outer two are further than that from each other.
    table = _capacity([("tauron", f"Dolina sekcja {i}", 10.0 + i) for i in range(len(points))])
    table["x_2180"], table["y_2180"] = points, 0.0
    layer = build_gpz_capacity_layer(table, gpz_candidates([FAR]), stations=station_points([FAR]))[0]
    assert [i.osm_id for i in layer.items] == [2] * len(points)
    assert [i.mw for i in layer.items] == [None] * len(points)
    assert published_headroom_fact(SITE.geom, layer, CFG) is None


def test_a_new_station_note_replaces_the_old_one():
    old = _fact([("energa", "Dolina", 12.0)], [NEAR, FAR])[1].value
    new = _fact([("energa", "Dolina", 12.0)], [FAR])[1].value | {"label": "GPZ Beta"}
    item = {"key": "grid_headroom", "explanation_pl": "Operator podaje 12 MW."}
    once = with_current_wording([item], 5, old)
    [twice] = with_current_wording(once, 5, new)
    assert twice["explanation_pl"] == f"Operator podaje 12 MW. {published_gpz_text(new)}"
