"""Area zones: 5 ha instead of 10 ha within 50 km of central Warsaw (TAK Partners checklist v1.6)."""

from __future__ import annotations

import geopandas as gpd
import pytest
from pydantic import ValidationError
from shapely.geometry import LineString, Point, box

from dclh_pipeline.config import load_profiles, load_scoring
from dclh_pipeline.model.features import Line, SiteLayers, Substation, build_grid_index
from dclh_pipeline.model.grid import SubstationClass
from dclh_pipeline.profiles import profile_verdicts
from dclh_pipeline.scoring.engine import score_site
from dclh_pipeline.scoring.zones import area_zone, lowest_ha_min, zoned_config, zoned_profiles
from dclh_pipeline.search import run_search
from tests.unit.test_scoring import F, full_features

CFG = load_scoring()
PROFILES = load_profiles()
PKIN = (636_979.0, 486_965.0)  # Pałac Kultury i Nauki in EPSG:2180, the configured centre of Warsaw


def square_ha(cx: float, cy: float, ha: float):
    half = (ha * 10_000) ** 0.5 / 2
    return box(cx - half, cy - half, cx + half, cy + half)


def test_config_defines_the_warsaw_zone() -> None:
    (zone,) = CFG.area_zones
    assert (zone.name, zone.centre_2180, zone.radius_km, zone.ha_min) == ("Warszawa", PKIN, 50, 5)
    assert zone.mw_per_ha == 12  # 60 MW on 5 ha, so the target project still fits the minimum


@pytest.mark.parametrize(
    ("dx_km", "inside"),
    [(0, True), (49.9, True), (50.0, True), (50.1, False), (-120, False)],
)
def test_zone_is_decided_by_the_centroid_distance(dx_km: float, inside: bool) -> None:
    geom = square_ha(PKIN[0] + dx_km * 1000, PKIN[1], 6)
    assert (area_zone(CFG, geom) is not None) is inside


def test_a_site_reaching_into_the_circle_with_its_centroid_outside_is_not_in_the_zone() -> None:
    # 2 km wide strip from 49 km to 51 km east: the centroid is at 50.5 km.
    strip = box(PKIN[0] + 49_000, PKIN[1], PKIN[0] + 52_000, PKIN[1] + 100)
    assert area_zone(CFG, strip) is None


def test_no_geometry_or_no_zones_means_no_zone() -> None:
    assert area_zone(CFG, None) is None
    no_zones = CFG.model_copy(update={"area_zones": ()})
    assert area_zone(no_zones, square_ha(*PKIN, 6)) is None
    assert zoned_config(CFG, None) is CFG


def test_zoned_config_lowers_minimum_ideal_range_and_sets_density() -> None:
    t = zoned_config(CFG, CFG.area_zones[0]).target
    assert (t.ha_min, t.ha_ideal, t.mw_per_ha) == (5, (5, CFG.target.ha_ideal[1]), 12)
    assert (t.mw_min, t.target_mw) == (CFG.target.mw_min, CFG.target.target_mw)


def test_seven_hectares_pass_near_warsaw_and_fail_elsewhere() -> None:
    f = full_features(area_ha=F(7.0))
    plain = score_site(f, CFG)
    assert [e.key for e in plain.exclusions] == ["area_below_min"]
    warsaw = score_site(f, zoned_config(CFG, CFG.area_zones[0]))
    assert not warsaw.exclusions
    # 7 ha × 12 MW/ha = 84 MW land capacity: the 60 MW project fits, 2 ha spare, no "below 60 MW" flag.
    assert (warsaw.estimated_mw, warsaw.project_mw, warsaw.spare_ha) == pytest.approx((84, 60, 2))
    assert not any("poniżej minimum" in fl for fl in warsaw.flags_pl)
    size = next(i for i in warsaw.items if i.key == "land_size")
    assert size.points == size.max_points  # 7 ha is in the zone's ideal range 5–30 ha


def test_four_hectares_stay_excluded_near_warsaw() -> None:
    s = score_site(full_features(area_ha=F(4.0)), zoned_config(CFG, CFG.area_zones[0]))
    assert [e.key for e in s.exclusions] == ["area_below_min"]
    assert "4,000 ha < 5 ha" in s.exclusions[0].reason_pl


def test_net_area_and_housing_filters_use_the_zone_minimum() -> None:
    # 12 ha with 40% forest leaves 7,2 ha: built around near Warsaw, excluded elsewhere.
    forest = full_features(area_ha=F(12.0), forest_pct=F(40.0))
    assert "forest_pct_over" in {e.key for e in score_site(forest, CFG).exclusions}
    assert not score_site(forest, zoned_config(CFG, CFG.area_zones[0])).exclusions
    housing = full_features(area_ha=F(12.0), residential_min_m=F(20.0), residential_clear_ha=F(6.0))
    assert "residential_within_m" in {e.key for e in score_site(housing, CFG).exclusions}
    zoned = score_site(housing, zoned_config(CFG, CFG.area_zones[0]))
    assert "residential_within_m" not in {e.key for e in zoned.exclusions}


def test_built_profile_minimum_drops_to_the_zone_container_minimum_stays() -> None:
    zoned = zoned_profiles(PROFILES, CFG.area_zones[0])
    assert zoned.profiles["built"].min_area_ha == 5
    assert zoned.profiles["container"].min_area_ha == PROFILES.profiles["container"].min_area_ha
    f = full_features(area_ha=F(7.0))
    assert any(b.key == "area" for b in profile_verdicts(f, PROFILES)["built"].blockers)
    assert not any(b.key == "area" for b in profile_verdicts(f, zoned)["built"].blockers)
    assert zoned_profiles(PROFILES, None) is PROFILES


def test_lowest_minimum_of_a_search_area() -> None:
    assert lowest_ha_min(CFG, square_ha(PKIN[0] - 30_000, PKIN[1], 100)) == 5
    assert lowest_ha_min(CFG, square_ha(PKIN[0] - 200_000, PKIN[1], 100)) == 10
    # A powiat that only touches the circle at its edge may still hold zone sites.
    edge = box(PKIN[0] + 49_000, PKIN[1], PKIN[0] + 80_000, PKIN[1] + 10_000)
    assert lowest_ha_min(CFG, edge) == 5


def test_zone_minimum_must_lie_between_parcel_minimum_and_target_minimum() -> None:
    raw = CFG.model_dump()
    raw["area_zones"] = [{"name": "X", "centre_2180": Point(PKIN).coords[0], "radius_km": 50, "ha_min": 12}]
    with pytest.raises(ValidationError, match="area_zones"):
        type(CFG).model_validate(raw)


def _search(cx: float, cy: float):
    grid = build_grid_index(
        [Substation(1, SubstationClass.GPZ_110_SN, (110_000, 15_000), Point(cx + 900, cy + 200))],
        [Line(10, 110_000, LineString([(cx + 1_000, cy - 5_000), (cx + 1_000, cy + 5_000)]))],
    )
    rows = [
        ("seven-a", box(cx, cy, cx + 350, cy + 100)),  # 3.5 ha
        ("seven-b", box(cx, cy + 100, cx + 350, cy + 200)),  # 3.5 ha -> one 7 ha site
        ("four", box(cx + 2_000, cy, cx + 2_200, cy + 200)),  # 4 ha: under both minimums
    ]
    parcels = gpd.GeoDataFrame({"parcel_id": [r[0] for r in rows]}, geometry=[r[1] for r in rows], crs=2180)
    area = box(cx - 10_000, cy - 10_000, cx + 10_000, cy + 10_000)
    return run_search(area, SiteLayers(grid=grid), CFG, lambda tiles: parcels)


def test_search_keeps_a_seven_hectare_cluster_near_warsaw_only() -> None:
    near = _search(PKIN[0] - 20_000, PKIN[1])  # Pruszków direction, 20 km west of the centre
    assert near.report.clusters == 2 and near.report.clusters_below_min_area == 1
    (site,) = near.scored
    assert site.site.parcel_ids == ("seven-a", "seven-b") and not site.score.excluded
    assert site.zone is not None and site.score.estimated_mw == pytest.approx(84)
    far = _search(PKIN[0] - 200_000, PKIN[1])  # 200 km west: the 10 ha rule
    assert far.report.clusters_below_min_area == 2 and far.scored == []


@pytest.mark.parametrize(("cell", "expected"), [(650, [27, 27, 36]), (660, [9, 27, 27, 27])])
def test_split_site_uses_each_pieces_minimum_in_a_powiat_crossing_the_zone(
    cell: int, expected: list[int]
) -> None:
    # A 90 ha strip cuts into 27 + 27 + 27 + 9 ha. Its tail must rejoin outside the zone only.
    x = int(cell * (CFG.target.large_site_split_ha * 10_000) ** 0.5)
    y = PKIN[1]
    area = box(PKIN[0] - 60_000, y - 100, PKIN[0] - 40_000, y + 500)
    grid = build_grid_index([], [Line(1, 110_000, LineString([(x, y), (x + 3000, y)]))])
    parcels = gpd.GeoDataFrame(
        {"parcel_id": [str(i) for i in range(30)]},
        geometry=[box(x + i * 100, y, x + (i + 1) * 100, y + 300) for i in range(30)],
        crs=2180,
    )
    result = run_search(area, SiteLayers(grid=grid), CFG, lambda tiles: parcels)
    assert sorted(s.site.area_ha for s in result.scored) == expected
