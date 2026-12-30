"""Distances at their limit and parcels on a powiat border (EPSG:2180, metres)."""

from __future__ import annotations

import math
from types import SimpleNamespace

import geopandas as gpd
import pytest
import shapely
from shapely import union_all
from shapely.affinity import translate
from shapely.geometry import LineString, Point, Polygon, box
from shapely.geometry.base import BaseGeometry

from dclh_pipeline.config import load_scoring
from dclh_pipeline.layers import powiats_before
from dclh_pipeline.model.features import GeomIndex, Line, SiteLayers, Substation, build_grid_index
from dclh_pipeline.model.grid import SubstationClass
from dclh_pipeline.search import grid_seed_area, near_grid, owned_by, run_search

CFG = load_scoring().model_copy(update={"area_zones": ()})
X0, Y0 = 400_000.0, 500_000.0
AREA = box(X0 - 60_000, Y0 - 60_000, X0 + 60_000, Y0 + 60_000)
NODE = Substation(1, SubstationClass.NODE_220_400, (400_000,), Point(X0, Y0))
LIMIT = CFG.prefilter.node_220_400_km * 1000
# On a side of the 32-sided buffer polygon, in its middle (where it lay 120 m inside the circle), and on a corner.
ANGLES = [math.pi / 32, 0.0, math.pi / 2 + math.pi / 32, 4.0]


def square_at(distance_m: float, angle: float, side: float = 400.0) -> Polygon:
    """A square whose nearest point to (X0, Y0) is a corner exactly `distance_m` away in the given direction."""
    dx, dy = math.cos(angle), math.sin(angle)
    x, y = X0 + distance_m * dx, Y0 + distance_m * dy
    return box(min(x, x + math.copysign(side, dx)), min(y, y + math.copysign(side, dy)),
               max(x, x + math.copysign(side, dx)), max(y, y + math.copysign(side, dy)))  # fmt: skip


def frame(*geoms: BaseGeometry) -> gpd.GeoDataFrame:
    return gpd.GeoDataFrame(
        {"parcel_id": [f"p{i}" for i in range(len(geoms))]}, geometry=list(geoms), crs=2180
    )


@pytest.mark.parametrize("angle", ANGLES)
@pytest.mark.parametrize(("km", "found"), [(24.95, True), (24.999, True), (25.001, False), (25.1, False)])
def test_a_parcel_near_the_node_limit_is_found_by_its_exact_distance(
    angle: float, km: float, found: bool
) -> None:
    parcel = square_at(km * 1000, angle)
    assert parcel.distance(NODE.geom) == pytest.approx(km * 1000, abs=0.01)
    result = run_search(AREA, SiteLayers(grid=build_grid_index([NODE], [])), CFG, lambda tiles: frame(parcel))
    assert (len(result.scored) == 1) is found


def test_the_limit_itself_counts() -> None:
    grid = build_grid_index([NODE], [])
    at = box(X0 + LIMIT, Y0 - 100, X0 + LIMIT + 400, Y0 + 100)
    assert near_grid(frame(at).geometry, AREA, grid, CFG.prefilter).tolist() == [True]


def test_the_seed_covers_the_whole_circle_and_little_more() -> None:
    seed = grid_seed_area(AREA, build_grid_index([NODE], []), CFG.prefilter)
    circle = Point(X0, Y0).buffer(LIMIT, quad_segs=512)
    assert circle.difference(seed).area < 1.0
    assert seed.area / circle.area < 1.01


@pytest.mark.parametrize("target", [Point(0, 0), LineString([(0, -50), (0, 50)]), box(-20, -20, 0, 20)])
@pytest.mark.parametrize("shape", [Point(0, 0), LineString([(0, 0), (30, 5)]), box(0, -5, 10, 5)])
@pytest.mark.parametrize(("gap", "hit"), [(2_999.99, True), (3_000.0, True), (3_000.01, False)])
def test_an_index_search_is_exact_for_points_lines_and_polygons(
    target: BaseGeometry, shape: BaseGeometry, gap: float, hit: bool
) -> None:
    index = GeomIndex([target])
    moved = translate(shape, gap, 0)
    assert (index.indices_within_m(moved, 3_000.0) == [0]) is hit
    assert index.any_within_m([moved, translate(moved, 9_000, 0)], 3_000.0).tolist() == [hit, False]


def test_a_diagonal_neighbour_just_inside_the_radius_is_found() -> None:
    # Between two corners of the buffer polygon the old search lost up to 0.12% of the radius.
    angle, r = math.pi / 64, 2_999.0
    index = GeomIndex([Point(r * math.cos(angle), r * math.sin(angle))])
    assert index.indices_within_m(Point(0, 0), 3_000.0) == [0]


def test_an_empty_index_is_near_nothing() -> None:
    assert GeomIndex([]).any_within_m([Point(0, 0)], 1e9).tolist() == [False]
    assert GeomIndex([Point(0, 0)]).any_within_m([], 1.0).tolist() == []


def test_only_the_land_inside_the_area_makes_a_parcel_near() -> None:
    # The parcel reaches the node's 25 km only with its part outside the searched area.
    west = box(X0 + LIMIT + 50, Y0 - 5_000, X0 + 60_000, Y0 + 5_000)
    parcel = box(X0 + LIMIT - 100, Y0, X0 + LIMIT + 900, Y0 + 400)
    grid = build_grid_index([NODE], [])
    assert near_grid(frame(parcel).geometry, west, grid, CFG.prefilter).tolist() == [False]
    assert near_grid(frame(parcel).geometry, AREA, grid, CFG.prefilter).tolist() == [True]


def test_only_parcels_on_the_border_of_the_area_are_cut(monkeypatch: pytest.MonkeyPatch) -> None:
    # Cutting every parcel of a powiat took minutes; those inside stay as they are.
    cut: list[int] = []
    real = shapely.intersection
    monkeypatch.setattr(shapely, "intersection", lambda a, b: (cut.append(len(a)), real(a, b))[1])
    inside, crossing = box(X0, Y0, X0 + 100, Y0 + 100), box(X0 - 50, Y0 + 200, X0 + 50, Y0 + 300)
    area = box(X0 - 10, Y0 - 5_000, X0 + 60_000, Y0 + 5_000)
    before = [inside.wkt, crossing.wkt]
    parcels = frame(inside, crossing).geometry
    assert near_grid(parcels, area, build_grid_index([NODE], []), CFG.prefilter).tolist() == [True, True]
    assert cut == [1] and [g.wkt for g in parcels] == before


# --- a representative point exactly on the shared border -------------------------------------------------------

WEST, EAST = box(X0 - 20_000, Y0 - 20_000, X0, Y0 + 20_000), box(X0, Y0 - 20_000, X0 + 20_000, Y0 + 20_000)
LINE = Line(10, 110_000, LineString([(X0 - 9_000, Y0), (X0 + 9_000, Y0)]))


def test_a_parcel_centred_on_the_border_belongs_to_exactly_one_powiat() -> None:
    parcel = box(X0 - 200, Y0, X0 + 200, Y0 + 400)  # 16 ha
    assert parcel.representative_point().x == X0
    layers = SiteLayers(grid=build_grid_index([], [LINE]))
    in_west = run_search(WEST, layers, CFG, lambda tiles: frame(parcel), areas_before=None)
    in_east = run_search(EAST, layers, CFG, lambda tiles: frame(parcel), areas_before=WEST)
    assert [len(in_west.scored), len(in_east.scored)] == [1, 0]


def test_every_point_has_one_owner_also_where_three_powiats_meet() -> None:
    areas = [WEST, box(X0, Y0, X0 + 20_000, Y0 + 20_000), box(X0, Y0 - 20_000, X0 + 20_000, Y0)]
    points = gpd.GeoSeries(
        [Point(X0, Y0), Point(X0, Y0 + 5), Point(X0, Y0 - 5), Point(X0 + 5, Y0), Point(X0 - 5, Y0)], crs=2180
    )
    owners = sum(
        owned_by(points, a, union_all(areas[:i]) if i else None).astype(int) for i, a in enumerate(areas)
    )
    assert owners.tolist() == [1] * len(points)


def test_a_powiat_yields_the_border_to_its_neighbours_with_a_lower_code_only() -> None:
    far = translate(WEST, -100_000, 0)
    admin = gpd.GeoDataFrame(
        {"level": ["powiat", "powiat", "powiat", "gmina"], "teryt": ["0201", "1412", "0202", "0201011"]},
        geometry=[WEST, EAST, far, WEST],
        crs=2180,
    )
    static = SimpleNamespace(admin=admin)
    before_east = powiats_before(static, admin.iloc[1])  # type: ignore[arg-type]
    assert before_east is not None and before_east.equals(WEST)
    assert powiats_before(static, admin.iloc[0]) is None  # type: ignore[arg-type]
