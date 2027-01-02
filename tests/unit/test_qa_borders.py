"""Land on a powiat border: today's search against a joint one (Codex audit, P1.2). Synthetic parcels only."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import geopandas as gpd
import pytest
from shapely.geometry import LineString, Point, box
from shapely.geometry.base import BaseGeometry

from dclh_pipeline.config import ScoringConfig, load_scoring
from dclh_pipeline.http import PoliteClient
from dclh_pipeline.model.features import GridIndex, Line, Substation, build_grid_index
from dclh_pipeline.model.grid import SubstationClass
from dclh_pipeline.qa import borders
from dclh_pipeline.qa.borders import borders_data, parcels_from_snapshots
from dclh_pipeline.snapshots import SnapshotStore
from dclh_pipeline.sources.egib import EgibConnector
from tests.unit.test_egib import TILE_A, read, serve, spec

CFG = load_scoring().model_copy(update={"area_zones": ()})  # the 10 ha rule everywhere
X, Y = 400_000.0, 500_000.0
WEST, EAST = box(X - 9_000, Y - 9_000, X, Y + 9_000), box(X, Y - 9_000, X + 9_000, Y + 9_000)
AREAS = {"9901": WEST, "9902": EAST}
GRID = build_grid_index([], [Line(1, 110_000, LineString([(X, Y - 9_000), (X, Y + 9_000)]))])


def run(
    rows: dict[str, BaseGeometry], grid: GridIndex = GRID, areas: Any = AREAS, cfg: ScoringConfig = CFG
) -> dict[str, Any]:
    frame = gpd.GeoDataFrame({"parcel_id": list(rows)}, geometry=list(rows.values()), crs=2180)
    return borders_data(areas, frame, grid, cfg)


def west(ha: float, y: float = Y) -> BaseGeometry:
    return box(X - ha * 50, y, X, y + 200)  # 200 m high, up to the border


def east(ha: float, y: float = Y) -> BaseGeometry:
    return box(X, y, X + ha * 50, y + 200)


def test_two_halves_of_6_ha_make_a_new_12_ha_site_only_together() -> None:
    out = run({"a": west(6), "b": east(6)})
    assert out["variants"]["A_per_powiat"]["sites"] == 0
    assert out["variants"]["B_joint"] == {"sites": 1, "ha": 12.0}
    diff = out["joint_vs_per_powiat"]
    assert (diff["new"], diff["cross_border_sites"], diff["new_sites_ha"]) == (1, 1, 12.0)
    assert out["border_pairs"] == 1


def test_two_sites_of_12_ha_merge() -> None:
    diff = run({"a": west(12), "b": east(12)})["joint_vs_per_powiat"]
    assert (diff["sites_before"], diff["sites_after"], diff["merge"], diff["new"]) == (2, 1, 1, 0)


def test_production_joining_finds_the_same_land_in_any_order() -> None:
    out = run({"a": west(6), "b": east(6), "c": west(12, Y + 1_000), "d": east(12, Y + 1_000)})
    joining = out["production_joining"]
    assert (joining["sites"], joining["joined_sites"], joining["parcels_in_two_sites"]) == (2, 2, 0)
    assert (joining["changed_by_a_second_round"], joining["not_found_in_reverse_order"]) == (0, 0)
    diff = joining["compared_with_per_powiat"]
    assert (diff["new"], diff["merge"], diff["old_sites_lost"]) == (1, 1, 0)


def test_production_joining_keeps_land_apart_over_the_cut_size_and_below_the_minimum() -> None:
    small = run({"a": west(4), "b": east(4)})["production_joining"]
    assert (small["sites"], small["joined_sites"]) == (0, 0)
    large = run({"a": west(50), "b": east(50)})["production_joining"]
    assert (large["sites"], large["joined_sites"]) == (2, 0)


def test_land_too_small_with_one_neighbour_stays_free_for_the_next() -> None:
    # 4 ha in each of three powiaty that meet at a corner: two make 8 ha, three make 12 ha.
    areas = {
        "9901": WEST,
        "9902": box(X, Y, X + 9_000, Y + 9_000),
        "9903": box(X, Y - 9_000, X + 9_000, Y),
    }
    rows = {
        "a": box(X - 200, Y - 100, X, Y + 100),
        "b": box(X, Y, X + 200, Y + 200),
        "c": box(X, Y - 200, X + 200, Y),
    }
    joining = run(rows, areas=areas)["production_joining"]
    assert (joining["sites"], joining["joined_sites"], joining["not_found_in_reverse_order"]) == (1, 1, 0)


def test_a_site_that_gains_a_small_neighbour_is_an_extension() -> None:
    diff = run({"a": west(12), "b": east(3)})["joint_vs_per_powiat"]
    assert (diff["extension"], diff["merge"], diff["new"]) == (1, 0, 0)


def test_a_parcel_whose_point_lies_on_the_border_has_one_owner() -> None:
    parcels = run({"a": box(X - 100, Y, X + 100, Y + 200)})["parcels"]
    assert (parcels["owned"], parcels["unassigned"], parcels["multiply_assigned"]) == (1, 0, 0)


def test_a_parcel_24_95_km_from_a_station_is_found_and_the_old_buffer_missed_it() -> None:
    # In the middle of a side of the 32-sided polygon, where it lies furthest inside the circle.
    from math import cos, pi, sin

    at, turn = Point(X, Y), pi / 32
    grid = build_grid_index([Substation(1, SubstationClass.NODE_220_400, (400_000,), at)], [])
    cx, cy = X + 24_950 * cos(turn), Y + 24_950 * sin(turn)
    areas = {
        "9901": box(X, Y - 60_000, X + 24_000, Y + 60_000),
        "9902": box(X + 24_000, Y - 9_000, X + 60_000, Y + 9_000),
    }
    out = run({"a": box(cx, cy, cx + 400, cy + 400)}, grid, areas)
    assert out["parcels"]["near_grid"] == 1
    assert out["retrieval"]["missed_by_the_approximate_buffer"] == 1
    assert out["retrieval"]["missed_by_a_2_pct_wider_seed"] == 0


def test_fifteen_lots_of_0_8_ha_are_a_12_ha_site_only_without_the_parcel_minimum() -> None:
    lots = {f"l{i}": box(X - 40 * (i + 1), Y, X - 40 * i, Y + 200) for i in range(15)}
    out = run(lots)
    assert out["parcels"]["below_min_parcel"] == 15
    assert out["variants"]["A_per_powiat"]["sites"] == 0
    assert out["variants"]["D_per_powiat_no_parcel_minimum"] == {"sites": 1, "ha": 12.0}
    diff = out["no_parcel_minimum_vs_per_powiat"]
    assert (diff["new"], diff["cross_border_sites"]) == (1, 0)


def test_land_away_from_the_border_is_the_same_both_ways() -> None:
    out = run({"a": box(X - 2_000, Y, X - 1_400, Y + 200), "b": box(X + 1_400, Y, X + 2_000, Y + 200)})
    diff = out["joint_vs_per_powiat"]
    assert (diff["same"], diff["cross_border_sites"], diff["old_sites_split"], diff["old_sites_lost"]) == (
        2,
        0,
        0,
        0,
    )


def test_a_cut_across_the_border_is_left_to_a_person() -> None:
    # 120 ha in lots of 2 ha: the cut is a square grid, and its lines do not follow the border.
    rows = {
        f"p{i}-{j}": box(X - 600 + 100 * i, Y + 200 * j, X - 500 + 100 * i, Y + 200 * j + 200)
        for i in range(12)
        for j in range(5)
    }
    diff = run(rows)["joint_vs_per_powiat"]
    assert diff["cross_border_for_manual_review"] == diff["cross_border_sites"] > 0


def test_every_new_site_has_one_kind_and_no_parcel_is_named() -> None:
    out = run(
        {
            "secret-1": west(12),
            "secret-2": east(12),
            "secret-3": west(6, Y + 1_000),
            "secret-4": east(6, Y + 1_000),
        }
    )
    for key in (
        "joint_vs_per_powiat",
        "no_parcel_minimum_vs_per_powiat",
        "no_parcel_minimum_joint_vs_joint",
        "compact_minimum_vs_per_powiat",
    ):
        diff = out[key]
        assert sum(diff[k] for k in ("same", "new", "extension", "merge", "changed")) == diff["sites_after"]
    assert "secret" not in json.dumps(out)


def test_no_parcels_near_the_grid_is_zero_not_an_error() -> None:
    out = run({"a": box(X - 8_000, Y, X - 7_000, Y + 200)})
    assert out["variants"]["B_joint"]["sites"] == 0 and out["parcels"]["near_grid"] == 0


@pytest.mark.parametrize("codes", ["9901", "9901,9901", ""])
def test_the_command_wants_two_powiaty(codes: str) -> None:
    from typer.testing import CliRunner

    from dclh_pipeline.cli import app

    assert CliRunner().invoke(app, ["qa", "borders", codes]).exit_code == 2


def test_a_3_ha_minimum_counts_only_near_warsaw_and_leaves_the_config_alone() -> None:
    real = load_scoring()
    wx, wy = real.area_zones[0].centre_2180
    areas = {
        "9901": box(wx - 9_000, wy - 9_000, wx, wy + 9_000),
        "9902": box(wx, wy - 9_000, wx + 9_000, wy + 9_000),
    }
    grid = build_grid_index([], [Line(1, 110_000, LineString([(wx, wy - 9_000), (wx, wy + 9_000)]))])
    near = run({"a": box(wx - 400, wy, wx - 200, wy + 200)}, grid, areas, real)  # 4 ha
    assert near["variants"]["A_per_powiat"]["sites"] == 0
    assert near["compact_minimum_vs_per_powiat"]["new"] == 1
    far = run({"a": west(4)}, cfg=real)
    assert far["compact_minimum_vs_per_powiat"]["new"] == 0
    assert real.area_zones[0].ha_min == 5


def test_a_site_that_is_large_enough_only_across_a_road_is_counted() -> None:
    # 6 + 6 ha with a 4 m strip between them, all in one powiat, next to one 12 ha plot.
    out = run(
        {
            "a": box(X - 1_004, Y, X - 704, Y + 200),
            "b": box(X - 700, Y, X - 400, Y + 200),
            "c": west(12, Y + 1_000),
        }
    )
    assert out["variants"]["A_per_powiat"]["sites"] == 2
    assert out["contiguity"]["sites_in_pieces"] == 1
    assert out["contiguity"]["largest_piece_under_minimum"]["n"] == 1


def test_parcels_come_from_the_stored_pages_and_holes_are_said(
    tmp_path: Path, make_client: Callable[..., PoliteClient]
) -> None:
    store = SnapshotStore(tmp_path)
    handler = serve({(TILE_A, 0): read("tile_a_page1.gml"), (TILE_A, 2): read("tile_a_page2.gml")})
    connector = EgibConnector(spec(), bboxes=[(500_100, 500_100, 500_900, 500_900)], page_size=2)
    with make_client(handler) as client:
        snapshot = connector.fetch(client, store)
    area = box(500_000, 500_000, 500_500, 501_000)
    parcels, absent, tiles = parcels_from_snapshots(store, [area])
    assert sorted(parcels["parcel_id"]) == sorted(connector.parse(snapshot)["parcel_id"]) and absent == 0
    assert tiles == {(500_000.0, 500_000.0, 501_000.0, 501_000.0)}
    with pytest.raises(ValueError, match="no EGiB tiles"):
        parcels_from_snapshots(store, [box(0, 0, 10, 10)])
    next(p for p in tmp_path.rglob("*.gml.gz")).unlink()
    with pytest.raises(ValueError, match="would have holes"):
        parcels_from_snapshots(store, [area])
    snapshot.path.unlink()
    with pytest.raises(ValueError, match="1 stored downloads are elsewhere"):
        parcels_from_snapshots(store, [area])


def test_a_powiat_without_stored_parcels_stops_the_report(monkeypatch: pytest.MonkeyPatch) -> None:
    west_only = gpd.GeoDataFrame({"parcel_id": ["a"]}, geometry=[west(12)], crs=2180)
    static = SimpleNamespace(
        grid=GRID, osm_snapshot=SimpleNamespace(fetched_at=datetime.now(UTC), sha256="0" * 64)
    )
    monkeypatch.setattr(borders, "load_static_layers", lambda *_: static)
    monkeypatch.setattr(borders, "powiat_unit", lambda _, t: SimpleNamespace(geometry=AREAS[t]))
    monkeypatch.setattr(borders, "parcels_from_snapshots", lambda *_: (west_only, 3, set()))
    with pytest.raises(ValueError, match="no stored parcels of 9902"):
        borders.borders_report(["9901", "9902"])
    both = gpd.GeoDataFrame({"parcel_id": ["a", "b"]}, geometry=[west(12), east(12)], crs=2180)
    monkeypatch.setattr(borders, "parcels_from_snapshots", lambda *_: (both, 3, set()))
    report = borders.borders_report(["9901", "9902"])
    assert report["population_count"] == 2 and report["warnings"][0].startswith("3 stored EGiB downloads")
    assert report["data"]["tiles"]["stored"] == 0 and "never stored" in report["warnings"][1]
