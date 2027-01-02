"""The unbuilt part of a built-up cluster as a site of its own. Coordinates are metres (EPSG:2180)."""

from __future__ import annotations

import geopandas as gpd
import pytest
from shapely.geometry import LineString, Point, box
from shapely.geometry.base import BaseGeometry

from dclh_pipeline.config import load_profiles, load_scoring
from dclh_pipeline.model.features import GeomIndex, Layer, Line, SiteLayers, Substation, build_grid_index
from dclh_pipeline.model.free_land import CUT_FLAG, FREE_LAND_FLAG
from dclh_pipeline.model.grid import StationClass, SubstationClass
from dclh_pipeline.model.provenance import Confidence
from dclh_pipeline.profiles import profile_verdicts
from dclh_pipeline.search import SearchResult, run_search

BASE = load_scoring().model_copy(update={"area_zones": ()})
ON, OFF = (
    BASE.model_copy(update={"search": BASE.search.model_copy(update={"split_free_land": on})})
    for on in (True, False)
)
X0, Y0 = 640_000.0, 490_000.0
AREA = box(X0 - 20_000, Y0 - 20_000, X0 + 20_000, Y0 + 20_000)
# Three 400 x 400 m parcels (16 ha each) in a row; the hall takes 4 ha of the first: 8% of the cluster.
ROW = {c: box(X0 + i * 400, Y0, X0 + i * 400 + 400, Y0 + 400) for i, c in enumerate("abc")}
HALL = box(X0 + 50, Y0 + 50, X0 + 250, Y0 + 250)


def layer(*geoms: BaseGeometry) -> Layer:
    return Layer("bdot10k", GeomIndex(geoms), confidence=Confidence.VERIFIED)


def search(
    parcels: dict[str, BaseGeometry],
    *halls: BaseGeometry,
    cfg=ON,  # type: ignore[no-untyped-def]
    plant: BaseGeometry | None = None,
) -> SearchResult:
    subs = [Substation(1, SubstationClass.GPZ_110_SN, (110_000, 15_000), Point(X0 + 900, Y0 + 900))]
    if plant is not None:
        station = Substation(
            2,
            SubstationClass.GPZ_110_SN,
            (110_000,),
            plant.centroid,
            operator="Huta",
            station_class=StationClass.CUSTOMER,
        )
        subs.append(station)
    lines = [Line(10, 110_000, LineString([(X0 + 1_000, Y0 - 5_000), (X0 + 1_000, Y0 + 5_000)]))]
    frame = gpd.GeoDataFrame({"parcel_id": list(parcels)}, geometry=list(parcels.values()), crs=2180)
    layers = SiteLayers(
        grid=build_grid_index(subs, lines),
        buildings=layer(*halls),
        industrial=None if plant is None else layer(plant),
    )
    return run_search(AREA, layers, cfg, lambda tiles: frame, profiles=load_profiles(), powiat="1421")


def sites(result: SearchResult) -> dict[tuple[str, ...], list[str]]:
    return {s.site.parcel_ids: s.site.flags for s in result.scored if s.kind == "standard"}


def test_the_free_parcels_become_a_site_and_the_rest_stays_one() -> None:
    result = search(ROW, HALL)
    found = sites(result)
    assert set(found) == {("a",), ("b", "c")}
    assert FREE_LAND_FLAG in found["b", "c"] and CUT_FLAG in found["a",]
    assert result.report.clusters_cut_free == 1
    free = next(s for s in result.scored if s.site.parcel_ids == ("b", "c"))
    assert free.site.area_ha == pytest.approx(32) and free.site.estimated_mw == pytest.approx(192)
    assert free.features.built_up_pct is not None and free.features.built_up_pct.value == 0
    # The halls next door are not land the free part could grow into.
    assert free.features.expansion_ha is not None and free.features.expansion_ha.value == 0
    # An empty parcel can be the plant's yard: never "Warto" before a look at the photo.
    rest = next(s for s in result.scored if s.site.parcel_ids == ("a",))
    for site, asks in ((free, True), (rest, False)):
        verdict = profile_verdicts(site.features, load_profiles())["built"]
        assert ("built_neighbour" in verdict.caps) is asks
        assert ("built_neighbour" in {c.key for c in verdict.to_check}) is asks
    # The neighbours' searches see the same pieces as the site list.
    assert {p.parcel_ids for p in result.border_pieces or []} <= set(found)


def test_switched_off_the_cluster_stays_whole() -> None:
    result = search(ROW, HALL, cfg=OFF)
    assert set(sites(result)) == {("a", "b", "c")} and result.report.clusters_cut_free == 0


def test_a_few_buildings_do_not_cut_a_site() -> None:
    small = box(X0 + 50, Y0 + 50, X0 + 150, Y0 + 250)  # 2 of 48 ha: 4%
    assert set(sites(search(ROW, small))) == {("a", "b", "c")}


def test_nothing_is_cut_when_no_free_piece_is_large_enough() -> None:
    narrow = {"a": ROW["a"], "b": box(X0 + 400, Y0, X0 + 600, Y0 + 400)}  # b: 8 ha, under 10
    assert set(sites(search(narrow, HALL))) == {("a", "b")}


def test_free_parcels_on_two_sides_of_the_hall_are_two_sites() -> None:
    hall = box(X0 + 450, Y0 + 50, X0 + 750, Y0 + 250)  # on b, in the middle
    assert set(sites(search(ROW, hall))) == {("a",), ("b",), ("c",)}


def test_one_large_parcel_with_a_hall_is_never_divided() -> None:
    whole = {"a": box(X0, Y0, X0 + 1_200, Y0 + 400)}
    assert set(sites(search(whole, HALL))) == {("a",)}


def test_a_powered_brownfield_stays_whole() -> None:
    plant = box(X0, Y0, X0 + 1_200, Y0 + 400)
    assert set(sites(search(ROW, HALL, plant=plant))) == {("a", "b", "c")}
