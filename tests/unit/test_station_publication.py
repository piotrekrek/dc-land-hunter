"""The GPZ used for distance and the one with load headroom must be identical."""

from dataclasses import replace

import pytest
from shapely.geometry import Point

from dclh_pipeline.model.capacity import build_gpz_capacity_layer
from dclh_pipeline.model.features import GpzCapacityLayer, SiteLayers, build_grid_index, build_site_features
from dclh_pipeline.model.gpz_match import gpz_candidates
from dclh_pipeline.model.grid import StationClass
from dclh_pipeline.profiles import features_from_detail
from dclh_pipeline.scoring.rating import to_jsonable
from tests.unit.test_capacity_features import CFG, _capacity, _site, _subs

SITE = _site(0, 0)
A, B = [
    replace(s, station_class=StationClass.OPERATOR_GPZ, geom=Point(x, 0))
    for s, x in zip(_subs(), [1100, 4100], strict=True)
]


def measure(subs, layer):
    return build_site_features(SITE, SiteLayers(grid=build_grid_index(subs, []), capacity=layer), CFG)


def test_distant_capacity_is_not_combined_with_nearby_station():
    table = _capacity([("energa", B.name, 60.0)])
    layer, _ = build_gpz_capacity_layer(table, gpz_candidates([A, B]))
    f = measure([A, B], layer)
    assert f.dist_gpz110_operator_km.value == 1
    assert f.published_gpz_headroom_mw is None
    only = measure([B], layer)
    assert only.dist_gpz110_operator_km.value == 4
    assert only.published_gpz_headroom_mw.value == 60
    assert only.published_gpz_osm_id.value == B.osm_id
    assert features_from_detail(to_jsonable(only)) == only
    legacy = to_jsonable(only)
    del legacy["published_gpz_osm_id"]
    assert features_from_detail(legacy).published_gpz_headroom_mw is None


def test_group_zero_and_conflicts():
    table = _capacity([("energa", A.name, 0), ("energa", B.name, 60)])
    table["group_name"] = ["Alpha", "Beta"]
    layer, _ = build_gpz_capacity_layer(table, gpz_candidates([A, B]))
    f = measure([B, A], layer)
    assert f.published_gpz_headroom_mw.value == 0
    assert f.published_gpz_group.value == "Alpha"
    duplicate = replace(layer.items[0], mw=13.0)
    assert (
        measure([A, B], GpzCapacityLayer.build([*layer.items, duplicate])).published_gpz_headroom_mw is None
    )
    assert measure([A, replace(B, geom=Point(-1100, 0))], layer).published_gpz_headroom_mw is None
    assert measure([], layer).published_gpz_headroom_mw is None


@pytest.mark.parametrize(
    ("name", "x", "match"), [("Piaski", 1110, True), ("Piaski", 3000, False), ("Inna", 1110, False)]
)
def test_published_coordinates_require_identity(name, x, match):
    table = _capacity([("tauron", name, 22.0)])
    table["x_2180"], table["y_2180"] = x, 0
    layer, _ = build_gpz_capacity_layer(table, gpz_candidates([A]))
    f = measure([A], layer)
    assert (f.published_gpz_headroom_mw is not None) == match
    if match:
        assert f.published_gpz_match.value == "name_and_location"
        assert f.published_gpz_headroom_mw.confidence == "estimated"
