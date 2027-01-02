"""Joining clusters across a powiat border: pure geometry, and the layers a joined site is scored with."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from shapely import union_all
from shapely.geometry import box
from shapely.geometry.base import BaseGeometry

from dclh_pipeline import powiat_search
from dclh_pipeline.config import load_scoring
from dclh_pipeline.layers import AreaLayers, merge_area_layers
from dclh_pipeline.model.features import GeomIndex, Layer, ZoningLayer
from dclh_pipeline.model.joining import Piece, border_pieces, join_pieces
from dclh_pipeline.model.sites import FREE_LAND_FLAG, Parcel, cluster_sites, parcel_site
from dclh_pipeline.powiat_search import score_joined
from dclh_pipeline.scoring.types import ZoningKind
from dclh_pipeline.search import SearchDeadlineError
from tests.unit.test_scoring_run import TARGET_KW, X0, Y0, layers

CFG = load_scoring()


def piece(powiat: str, name: str, x: float, y: float, w: float, h: float) -> Piece:
    return Piece(powiat, (name,), box(X0 + x, Y0 + y, X0 + x + w, Y0 + y + h))


def join(
    own: list[Piece], others: list[Piece], max_ha: float = 80
) -> list[tuple[tuple[str, ...], tuple[str, ...]]]:
    return sorted(
        (j.site.parcel_ids, j.powiats) for j in join_pieces(own, others, max_ha=max_ha, mw_per_ha=6)
    )


LEFT = piece("0201", "a", -300, 0, 300, 200)  # 6 ha, up to the border at x = 0
RIGHT = piece("0202", "b", 0, 0, 400, 200)  # 8 ha


def test_two_pieces_below_the_minimum_make_one_site() -> None:
    (joined,) = join_pieces([LEFT], [RIGHT], max_ha=80, mw_per_ha=6)
    assert joined.site.area_ha == pytest.approx(14)
    assert joined.site.estimated_mw == pytest.approx(84)
    assert joined.powiats == ("0202", "0201")  # the larger share first
    # The id does not depend on the side it was searched from, and is the one a cluster of the same land has.
    (back,) = join_pieces([RIGHT], [LEFT], max_ha=80, mw_per_ha=6)
    (cluster,) = cluster_sites([Parcel(p.parcel_ids[0], None, p.geom) for p in (LEFT, RIGHT)], **TARGET_KW)
    assert joined.site.site_id == back.site.site_id == cluster.site_id


@pytest.mark.parametrize(("gap", "joins"), [(0, True), (5, True), (5.01, False)])
def test_the_gap_is_that_of_a_cluster(gap: float, joins: bool) -> None:
    assert bool(join([LEFT], [piece("0202", "b", gap, 0, 400, 200)])) is joins


def test_land_over_the_cut_size_is_not_joined() -> None:
    assert join([LEFT], [RIGHT], max_ha=14)
    assert join([LEFT], [RIGHT], max_ha=13.9) == []


def test_pieces_of_one_powiat_meet_only_through_the_other_side() -> None:
    below = piece("0201", "c", -300, -200, 290, 200)  # touches LEFT, cut off by its own search
    assert join([LEFT, below], []) == []
    assert join([LEFT, below], [RIGHT]) == [(("a", "b"), ("0202", "0201"))]
    through = piece("0202", "b", -8, -200, 100, 400)
    assert join([LEFT, below], [through]) == [(("a", "b", "c"), ("0201", "0202"))]


def test_a_neighbour_goes_to_the_smaller_partner_and_the_order_never_matters() -> None:
    small = piece("0201", "s", -100, 200, 100, 200)  # 2 ha
    big = piece("0201", "a", -300, 0, 300, 200)  # 6 ha
    mid = piece("0202", "b", 0, 0, 200, 400)  # 8 ha
    want = [(("b", "s"), ("0202", "0201"))]
    assert join([small, big], [mid], max_ha=12) == want
    assert join([big, small], [mid], max_ha=12) == want


def test_three_powiaty() -> None:
    third = piece("0203", "d", 0, 200, 400, 100)
    assert join([RIGHT], [LEFT, third]) == [(("a", "b", "d"), ("0202", "0201", "0203"))]
    # A join of two neighbours without this powiat is theirs to make.
    assert join([piece("0204", "z", 9_000, 0, 10, 10)], [LEFT, RIGHT]) == []


def test_only_clusters_at_the_border_are_kept_for_the_neighbours() -> None:
    area = box(X0, Y0, X0 + 1_000, Y0 + 1_000)
    sites = [
        parcel_site(Parcel(name, None, box(X0 + x, Y0 + 400, X0 + x + 50, Y0 + 450)), mw_per_ha=6)
        for name, x in (("edge", 0), ("near", 945), ("inside", 500))
    ]
    assert [p.parcel_ids for p in border_pieces(sites, area, "0201")] == [("edge",), ("near",)]


@pytest.mark.parametrize("side", ["own", "other", "none"])
def test_land_joined_with_a_free_part_keeps_the_question_about_the_plant(side: str) -> None:
    own, other = replace(LEFT, free_part=side == "own"), replace(RIGHT, free_part=side == "other")
    (joined,) = join_pieces([own], [other], max_ha=80, mw_per_ha=6)
    assert (FREE_LAND_FLAG in joined.site.flags) is (side != "none")


def test_a_border_piece_remembers_that_it_is_a_free_part() -> None:
    site = parcel_site(Parcel("edge", None, box(X0, Y0, X0 + 50, Y0 + 50)), mw_per_ha=6)
    area = box(X0, Y0, X0 + 1_000, Y0 + 1_000)
    free = replace(site, flags=[*site.flags, FREE_LAND_FLAG])
    assert [p.free_part for p in border_pieces([site, free], area, "0201")] == [False, True]


# --- layers --------------------

OLD, NEW = datetime(2026, 11, 1, tzinfo=UTC), datetime(2026, 12, 1, tzinfo=UTC)


def _layer(at: datetime, *geoms: BaseGeometry) -> Layer:
    return Layer("bdot10k", GeomIndex(geoms), at)


def _area(at: datetime, *geoms: BaseGeometry, zone: BaseGeometry | None = None) -> AreaLayers:
    one = _layer(at, *geoms)
    zones = () if zone is None else ((ZoningKind.PLAN_OGOLNY_SG, zone),)
    return AreaLayers(
        one, one, {"mining_area": one}, one, one, one, one, one, (ZoningLayer("ru", at, zones),), None
    )


def test_merged_layers_keep_both_sides_and_the_older_date() -> None:
    a, b = box(0, 0, 1, 1), box(5, 5, 6, 6)
    out = merge_area_layers(_area(NEW, a, zone=a), _area(OLD, b, zone=b))
    assert out.forest is not None and out.forest.index.geoms == (a, b) and out.forest.as_of == OLD
    assert [z for _, z in out.zoning[0].zones] == [a, b] and out.zoning[0].as_of == OLD


def test_a_layer_missing_on_one_side_is_missing_for_the_joined_site() -> None:
    out = merge_area_layers(_area(NEW, box(0, 0, 1, 1)), AreaLayers())
    assert out == AreaLayers()


def test_deposit_names_stay_with_their_shapes() -> None:
    a = AreaLayers(mining={"mineral_deposit": _layer(OLD, box(0, 0, 1, 1))})
    named = Layer("midas", GeomIndex([box(5, 5, 6, 6)]), OLD, attrs=({"name": "Złoże"},))
    out = merge_area_layers(a, AreaLayers(mining={"mineral_deposit": named}))
    assert out.mining is not None and out.mining["mineral_deposit"].attrs == ({}, {"name": "Złoże"})


# --- scoring --------------------


@pytest.fixture
def static(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    monkeypatch.setattr(powiat_search, "load_industrial", lambda _static, _area: None)

    def build(_static: object, area: AreaLayers, _industrial: object) -> object:
        base = layers()
        constraints = {} if area.flood is None else {"flood_10_or_1": area.flood}
        return base.__class__(**{**base.__dict__, "constraints": constraints})

    monkeypatch.setattr(powiat_search, "build_site_layers", build)
    return SimpleNamespace()


def test_a_flood_zone_across_the_border_counts(static: SimpleNamespace) -> None:
    joined = join_pieces([LEFT], [RIGHT], max_ha=80, mw_per_ha=6)
    asked: list[tuple[str, float]] = []

    def neighbour(teryt: str, land: BaseGeometry) -> AreaLayers:
        asked.append((teryt, land.area))
        return _area(OLD, RIGHT.geom)

    (scored,) = score_joined(joined, "0201", static, _area(NEW), neighbour, CFG)  # type: ignore[arg-type]
    assert scored.powiats == ("0202", "0201")
    flood = scored.features.flood_10_or_1_pct
    assert flood is not None and flood.value == pytest.approx(100 * 8 / 14) and flood.as_of == OLD
    assert asked == [("0202", pytest.approx(140_000))]


def test_without_the_neighbours_layers_the_land_is_not_joined(static: SimpleNamespace) -> None:
    joined = join_pieces([LEFT], [RIGHT, piece("0203", "d", -300, -400, 200, 400)], max_ha=80, mw_per_ha=6)

    def broken(teryt: str, land: BaseGeometry) -> AreaLayers:
        raise ValueError(teryt)

    assert score_joined(joined, "0201", static, _area(NEW), broken, CFG) == []  # type: ignore[arg-type]

    def late(teryt: str, land: BaseGeometry) -> AreaLayers:
        raise SearchDeadlineError("x")

    with pytest.raises(SearchDeadlineError):
        score_joined(joined, "0201", static, _area(NEW), late, CFG)  # type: ignore[arg-type]


def test_a_joined_piece_still_too_small_is_dropped_without_asking(static: SimpleNamespace) -> None:
    tiny = join_pieces(
        [piece("0201", "a", -100, 0, 100, 100)], [piece("0202", "b", 0, 0, 100, 100)], max_ha=80, mw_per_ha=6
    )
    assert len(tiny) == 1

    def never(teryt: str, land: BaseGeometry) -> AreaLayers:
        raise AssertionError

    assert score_joined(tiny, "0201", static, _area(NEW), never, CFG) == []  # type: ignore[arg-type]
    assert union_all([t.site.geom for t in tiny]).area == 20_000


def test_a_joined_site_rejected_for_its_buildings_does_not_hide_its_free_part(
    static: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    hall = Layer("bdot10k", GeomIndex([box(X0 + 50, Y0 + 50, X0 + 150, Y0 + 150)]), NEW)  # 1 of 14 ha
    build = powiat_search.build_site_layers
    monkeypatch.setattr(
        powiat_search,
        "build_site_layers",
        lambda *a: replace(build(*a), buildings=hall),
    )
    joined = join_pieces([LEFT], [RIGHT], max_ha=80, mw_per_ha=6)
    for split, kept in ((False, 1), (True, 0)):
        cfg = CFG.model_copy(update={"search": CFG.search.model_copy(update={"split_free_land": split})})
        found = score_joined(joined, "0201", static, _area(NEW), lambda t, land: _area(NEW), cfg)  # type: ignore[arg-type]
        assert len(found) == kept
