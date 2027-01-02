from __future__ import annotations

import math

import pytest
from shapely.geometry import box

from dclh_pipeline.config import load_scoring
from dclh_pipeline.model.sites import Parcel, Site, cluster_sites, expansion_ha

TARGET = load_scoring().target


def square(x: float, y: float, side: float = 100.0) -> object:
    return box(x, y, x + side, y + side)


def cluster(parcels: list[Parcel], **kwargs: float) -> list[Site]:
    """Clustering with the density and split threshold from config/scoring.yaml, as the search passes them."""
    return cluster_sites(
        parcels, mw_per_ha=TARGET.mw_per_ha, split_suggestion_ha=TARGET.large_site_split_ha, **kwargs
    )


def test_touching_parcels_form_one_site() -> None:
    sites = cluster(
        [
            Parcel("1", "Z1", square(0, 0)),
            Parcel("2", "Z1", square(100, 0)),  # shares an edge with parcel 1
        ]
    )
    assert len(sites) == 1
    assert sites[0].parcel_ids == ("1", "2")
    assert sites[0].area_ha == pytest.approx(2.0)
    assert "multi_parcel" in sites[0].flags


def test_gap_within_tolerance_joins_and_beyond_does_not() -> None:
    near = cluster([Parcel("1", "Z1", square(0, 0)), Parcel("2", "Z1", square(104, 0))])  # 4 m gap
    far = cluster([Parcel("1", "Z1", square(0, 0)), Parcel("2", "Z1", square(106, 0))])  # 6 m gap
    assert len(near) == 1
    assert len(far) == 2


def test_different_zones_never_merge() -> None:
    sites = cluster([Parcel("1", "Z1", square(0, 0)), Parcel("2", "Z2", square(100, 0))])
    assert len(sites) == 2
    assert {s.zone_id for s in sites} == {"Z1", "Z2"}


def test_unzoned_parcels_cluster_among_themselves() -> None:
    sites = cluster([Parcel("1", None, square(0, 0)), Parcel("2", None, square(100, 0))])
    assert len(sites) == 1
    assert "no_zone" in sites[0].flags


def test_large_site_gets_split_suggestion_and_mw_estimate() -> None:
    big = cluster([Parcel("1", "Z1", square(0, 0, side=1000))])[0]  # 100 ha
    assert big.area_ha == pytest.approx(100.0)
    assert big.needs_split_suggestion
    assert big.estimated_mw == pytest.approx(600.0)


def test_small_site_has_no_split_suggestion() -> None:
    site = cluster([Parcel("1", "Z1", square(0, 0, side=300))])[0]  # 9 ha
    assert not site.needs_split_suggestion


def test_compactness_of_a_square() -> None:
    site = cluster([Parcel("1", "Z1", square(0, 0))])[0]
    assert site.compactness == pytest.approx(math.pi / 4)  # 4·π·A / P² for a square


def test_site_id_is_stable_under_input_order() -> None:
    a = [Parcel("1", "Z1", square(0, 0)), Parcel("2", "Z1", square(100, 0))]
    b = list(reversed(a))
    assert cluster(a)[0].site_id == cluster(b)[0].site_id


def test_site_id_changes_with_zone() -> None:
    one = cluster([Parcel("1", "Z1", square(0, 0))])[0]
    two = cluster([Parcel("1", "Z2", square(0, 0))])[0]
    assert one.site_id != two.site_id


def test_split_suggestion_and_mw_density_come_from_the_arguments() -> None:
    parcel = [Parcel("1", "Z1", square(0, 0, side=1000))]  # 100 ha
    flagged = cluster_sites(parcel, mw_per_ha=5.0, split_suggestion_ha=50.0)[0]
    assert flagged.needs_split_suggestion
    assert flagged.estimated_mw == pytest.approx(500.0)
    calm = cluster_sites(parcel, mw_per_ha=5.0, split_suggestion_ha=120.0)[0]
    assert not calm.needs_split_suggestion


def test_oversized_cluster_is_cut_into_pieces_of_about_the_maximum() -> None:
    # A 1 km x 5 km strip of ten 10 ha parcels (100 ha each km², 500 ha total), all touching.
    strip = [Parcel(str(i), None, square(i * 500, 0, side=500)) for i in range(10)]
    whole = cluster(strip)
    assert len(whole) == 1 and whole[0].area_ha == pytest.approx(250.0)
    pieces = cluster(strip, max_site_ha=80.0)
    assert len(pieces) > 1
    assert sorted(pid for s in pieces for pid in s.parcel_ids) == sorted(str(i) for i in range(10))
    assert all("split_cluster" in s.flags for s in pieces)
    assert cluster(strip, max_site_ha=80.0) == pieces  # deterministic


def test_cluster_under_the_maximum_is_left_alone() -> None:
    sites = cluster([Parcel("1", None, square(0, 0, side=500))], max_site_ha=80.0)
    assert len(sites) == 1 and "split_cluster" not in sites[0].flags


def test_split_does_not_leave_a_contiguous_block_in_pieces_under_the_minimum() -> None:
    # Pruszków, obręb Reguły: three touching 4.3 ha parcels fell into different 80 ha grid cells, and the pieces
    # (4.3 ha and 8.8 ha) were dropped as under 10 ha. Here: 30 touching 3 ha strips (90 ha), cut by 894 m
    # cells into 27 + 27 + 27 + 9 ha; the 9 ha tail must join its neighbour.
    strip = [Parcel(str(i), None, box(i * 100, 0, i * 100 + 100, 300)) for i in range(30)]
    unmerged = cluster(strip, max_site_ha=80.0)
    assert min(s.area_ha for s in unmerged) == pytest.approx(9.0)  # the bug, without min_piece_ha
    pieces = cluster(strip, max_site_ha=80.0, min_piece_ha=10.0)
    assert sorted(round(s.area_ha) for s in pieces) == [27, 27, 36]
    assert sorted(int(pid) for s in pieces for pid in s.parcel_ids) == list(range(30))
    assert all("split_cluster" in s.flags for s in pieces)
    assert cluster(strip, max_site_ha=80.0, min_piece_ha=10.0) == pieces  # deterministic


def test_min_piece_ha_never_merges_separate_clusters() -> None:
    # Only pieces of one cut cluster are merged: a small cluster on its own stays small.
    sites = cluster(
        [Parcel("big", None, square(0, 0, side=1_000)), Parcel("small", None, square(2_000, 0, side=200))],
        max_site_ha=80.0,
        min_piece_ha=10.0,
    )
    assert ("small",) in [s.parcel_ids for s in sites]


def test_expansion_counts_near_parcels_outside_the_site_only() -> None:
    (site,) = cluster([Parcel("a", None, square(0, 0, 400)), Parcel("b", None, square(400, 0, 400))])  # 32 ha
    ids = ["a", "b", "touching", "gap-15m", "gap-30m", "far"]
    geoms = [
        square(0, 0, 400),  # already in the site
        square(400, 0, 400),  # already in the site
        square(800, 0, 100),  # 1 ha sharing an edge
        square(0, 415, 200),  # 4 ha across a 15 m road
        square(-230, 0, 200),  # 4 ha 30 m away: too far
        square(5_000, 5_000, 400),
    ]
    assert expansion_ha([site], ids, geoms)[site.site_id] == pytest.approx(5.0)


def test_expansion_counts_an_overlap_with_the_site_once_and_outside_it_only() -> None:
    (site,) = cluster([Parcel("a", None, square(0, 0, 400))])
    # A duplicate of a 1 ha neighbour, and a 1 ha neighbour overlapping the site by 0.25 ha (bad geometry).
    geoms = [square(0, 0, 400), square(400, 0, 100), square(400, 0, 100), square(350, 350, 100)]
    assert expansion_ha([site], ["a", "n1", "n1", "n2"], geoms)[site.site_id] == pytest.approx(1.75)


def test_expansion_is_zero_for_a_lone_site() -> None:
    (site,) = cluster([Parcel("a", None, square(0, 0, 400))])
    assert expansion_ha([site], ["a"], [square(0, 0, 400)]) == {site.site_id: 0.0}


@pytest.mark.parametrize(("dx", "count"), [(2.999, 1), (3.0, 1), (3.001, 2)])
def test_diagonal_gap_is_measured_exactly(dx: float, count: int) -> None:
    # A 3-4-5 triangle between corners. Two 6 ha pieces only clear the 10 ha minimum together.
    parcels = [Parcel("a", None, box(0, 0, 300, 200)), Parcel("b", None, box(300 + dx, 204, 600 + dx, 404))]
    assert len(cluster(parcels)) == count
