"""The search funnel on synthetic parcels. Coordinates are metres (EPSG:2180) near Warsaw."""

from __future__ import annotations

import geopandas as gpd
import pytest
from shapely.geometry import LineString, Point, box

from dclh_pipeline.config import ScoringConfig, load_scoring
from dclh_pipeline.model.features import Line, SiteLayers, Substation, build_grid_index
from dclh_pipeline.model.grid import SubstationClass
from dclh_pipeline.search import grid_seed_area, run_search, seed_tiles
from dclh_pipeline.sources.egib import BBox

# These fixtures lie near Warsaw; they test the 10 ha rule, so the Warsaw area zone is off (test_area_zones.py).
CFG = load_scoring().model_copy(update={"area_zones": ()})
X0, Y0 = 640_000.0, 490_000.0
AREA = box(X0 - 20_000, Y0 - 20_000, X0 + 20_000, Y0 + 20_000)


def grid():
    return build_grid_index(
        [Substation(1, SubstationClass.GPZ_110_SN, (110_000, 15_000), Point(X0 + 900, Y0 + 200))],
        [Line(10, 110_000, LineString([(X0 + 1_000, Y0 - 5_000), (X0 + 1_000, Y0 + 5_000)]))],
    )


def parcels() -> gpd.GeoDataFrame:
    rows = [
        ("near-a", box(X0, Y0, X0 + 400, Y0 + 400)),  # 16 ha, touches the next one
        ("near-b", box(X0 + 400, Y0, X0 + 800, Y0 + 400)),  # 16 ha -> one 32 ha site
        ("small", box(X0 + 2_000, Y0, X0 + 2_200, Y0 + 200)),  # 4 ha: below the minimum
        ("far", box(X0 + 15_000, Y0 + 15_000, X0 + 15_800, Y0 + 15_400)),  # 32 ha, outside every buffer
    ]
    return gpd.GeoDataFrame({"parcel_id": [r[0] for r in rows]}, geometry=[r[1] for r in rows], crs=2180)


def test_seed_is_the_union_of_prefilter_buffers_cut_to_the_area() -> None:
    seed = grid_seed_area(AREA, grid(), CFG.prefilter)
    assert seed.intersects(Point(X0 + 1_000, Y0 + 2_900))  # 2.9 km from the line
    assert not seed.intersects(Point(X0 + 15_400, Y0 + 15_200))  # far from line and GPZ
    assert seed.within(AREA)


def test_seed_is_empty_when_the_grid_is_far_from_the_area() -> None:
    elsewhere = box(X0 + 500_000, Y0, X0 + 510_000, Y0 + 10_000)
    assert grid_seed_area(elsewhere, grid(), CFG.prefilter).is_empty


def test_tiles_cover_only_the_seed_not_its_bounding_box() -> None:
    # An L shape: its bounding box is 2x2 km, the L touches 3 of the 4 tiles.
    seed = box(0, 0, 2_000, 900).union(box(0, 0, 900, 2_000))
    tiles = seed_tiles(seed)
    assert len(tiles) == 3 and (1_000.0, 1_000.0, 2_000.0, 2_000.0) not in tiles


def test_funnel_counts_and_scores_only_sites_of_minimum_area() -> None:
    requested: list[BBox] = []

    def fetch(tiles: list[BBox]) -> gpd.GeoDataFrame:
        requested.extend(tiles)
        return parcels()  # the source returns everything; the funnel must still drop the far parcel

    result = run_search(AREA, SiteLayers(grid=grid()), CFG, fetch)
    report = result.report
    assert report.tiles == len(requested) > 0
    assert report.parcels_fetched == 4 and report.parcels_in_seed == 3
    assert report.clusters == 2 and report.clusters_below_min_area == 1
    assert len(result.scored) == 1 and result.scored[0].site.area_ha == pytest.approx(32.0)
    assert result.scored[0].site.parcel_ids == ("near-a", "near-b")
    assert "seed_grid" in result.scored[0].site.flags
    assert not result.scored[0].score.excluded


def test_no_parcels_means_an_empty_result_not_an_error() -> None:
    empty = gpd.GeoDataFrame({"parcel_id": []}, geometry=[], crs=2180)
    result = run_search(AREA, SiteLayers(grid=grid()), CFG, lambda tiles: empty)
    assert result.scored == [] and result.report.parcels_fetched == 0


def test_no_seed_does_not_call_the_fetcher() -> None:
    def fetch(tiles: list[BBox]) -> gpd.GeoDataFrame:
        raise AssertionError("must not fetch without a seed")

    far = box(X0 + 500_000, Y0, X0 + 510_000, Y0 + 10_000)
    assert run_search(far, SiteLayers(grid=grid()), CFG, fetch).scored == []


def test_search_needs_the_grid() -> None:
    with pytest.raises(ValueError, match="grid"):
        run_search(AREA, SiteLayers(), CFG, lambda tiles: parcels())


def test_small_lots_do_not_chain_into_one_site() -> None:
    # A town: 400 lots of 0.04 ha in a 20 x 20 grid, plus one 16 ha field next to it.
    lots = [
        (f"lot-{i}-{j}", box(X0 + i * 20, Y0 + j * 20, X0 + i * 20 + 20, Y0 + j * 20 + 20))
        for i in range(20)
        for j in range(20)
    ]
    field = ("field", box(X0 + 400, Y0, X0 + 800, Y0 + 400))
    rows = [*lots, field]
    frame = gpd.GeoDataFrame({"parcel_id": [r[0] for r in rows]}, geometry=[r[1] for r in rows], crs=2180)
    result = run_search(AREA, SiteLayers(grid=grid()), CFG, lambda tiles: frame)
    assert result.report.parcels_below_min == 400
    assert [s.site.parcel_ids for s in result.scored] == [("field",)]


def test_flood_and_housing_layers_trigger_their_hard_filters() -> None:
    # The layers `dclh search` loads from isok and bdot10k: a flood zone over 24 of the 32 ha (8 ha left, under
    # 10 ha), and a terrace of houses across the middle of the site that leaves two 3.6 ha strips clear of the
    # 150 m zone (45 m x 800 m).
    from dclh_pipeline.model.features import GeomIndex, Layer
    from dclh_pipeline.model.provenance import Confidence

    flood = Layer("isok", GeomIndex([box(X0, Y0, X0 + 600, Y0 + 400)]), confidence=Confidence.VERIFIED)
    houses = Layer(
        "bdot10k", GeomIndex([box(X0 - 10, Y0 + 195, X0 + 810, Y0 + 205)]), confidence=Confidence.VERIFIED
    )
    layers = SiteLayers(grid=grid(), residential=houses, constraints={"flood_10_or_1": flood})
    result = run_search(AREA, layers, CFG, lambda tiles: parcels())
    (site,) = result.scored
    assert site.score.excluded and result.report.excluded == 1
    assert {e.key for e in site.score.exclusions} == {"flood_10_or_1_pct", "residential_within_m"}
    assert site.features.residential_min_m is not None
    assert site.features.residential_min_m.source_id == "bdot10k"
    assert site.features.residential_min_m.value == pytest.approx(0.0)
    assert site.features.residential_clear_ha is not None
    assert site.features.residential_clear_ha.value == pytest.approx(3.6)


def test_a_house_next_to_a_large_site_does_not_exclude_it() -> None:
    # Pruszków, obręb Reguły: 30-70 ha sites were excluded because one house stood 1-17 m from the edge.
    from dclh_pipeline.model.features import GeomIndex, Layer
    from dclh_pipeline.model.provenance import Confidence

    house = Layer(
        "bdot10k", GeomIndex([box(X0 + 802, Y0, X0 + 812, Y0 + 10)]), confidence=Confidence.VERIFIED
    )
    result = run_search(AREA, SiteLayers(grid=grid(), residential=house), CFG, lambda tiles: parcels())
    (site,) = result.scored
    assert not site.score.excluded
    assert (
        site.features.residential_min_m is not None
        and site.features.residential_min_m.value == pytest.approx(2.0)
    )
    assert any(i.key == "pen_residential" and i.points < 0 for i in site.score.items)


def test_split_pieces_under_the_minimum_join_a_neighbour_in_the_search() -> None:
    # 30 touching 3 ha strips (90 ha) are cut into 80 ha cells; the 9 ha tail must not be dropped.
    rows = [(f"s{i}", box(X0 + i * 100, Y0, X0 + i * 100 + 100, Y0 + 300)) for i in range(30)]
    frame = gpd.GeoDataFrame({"parcel_id": [r[0] for r in rows]}, geometry=[r[1] for r in rows], crs=2180)
    result = run_search(AREA, SiteLayers(grid=grid()), CFG, lambda tiles: frame)
    assert sorted(pid for s in result.scored for pid in s.site.parcel_ids) == sorted(r[0] for r in rows)
    assert result.report.clusters_below_min_area == 0


def test_loaded_layers_with_nothing_near_give_real_values_not_missing() -> None:
    from dclh_pipeline.model.features import GeomIndex, Layer

    far = box(X0 + 18_000, Y0 + 18_000, X0 + 18_010, Y0 + 18_010)
    layers = SiteLayers(
        grid=grid(),
        residential=Layer("bdot10k", GeomIndex([far])),
        constraints={"flood_10_or_1": Layer("isok", GeomIndex([]))},
    )
    (site,) = run_search(AREA, layers, CFG, lambda tiles: parcels()).scored
    assert not site.score.excluded
    assert site.features.flood_10_or_1_pct is not None and site.features.flood_10_or_1_pct.value == 0.0


def test_kimpzp_samples_only_kept_sites_and_outranks_the_register() -> None:
    from dclh_pipeline.model.features import GeomIndex, Layer, ZoningLayer
    from dclh_pipeline.model.provenance import Confidence
    from dclh_pipeline.scoring.types import ZoningKind

    pog = ZoningLayer("ru", None, ((ZoningKind.PLAN_OGOLNY_SG, box(X0 - 100, Y0 - 100, X0 + 900, Y0 + 500)),))
    asked: list[list[str]] = []

    def sample(sites):  # type: ignore[no-untyped-def]
        asked.append([s.site_id for s in sites])
        zones = tuple((ZoningKind.MPZP_PRODUCTION, s.geom) for s in sites)
        return ZoningLayer("kimpzp", None, zones, Confidence.ESTIMATED), {"plan": 3}

    result = run_search(
        AREA, SiteLayers(grid=grid(), zoning=(pog,)), CFG, lambda t: parcels(), sample_zoning=sample
    )
    (site,) = result.scored
    assert asked == [[site.site.site_id]]
    assert site.features.zoning is not None
    assert (site.features.zoning.value, site.features.zoning.source_id) == (
        ZoningKind.MPZP_PRODUCTION,
        "kimpzp",
    )
    assert result.report.kimpzp_answers == {"plan": 3}
    assert result.report.zoning == {"mpzp_production": 1}

    # An excluded site is not sampled: its zoning comes from the register alone.
    asked.clear()
    flood = Layer("isok", GeomIndex([box(X0, Y0, X0 + 600, Y0 + 400)]), confidence=Confidence.VERIFIED)
    layers = SiteLayers(grid=grid(), zoning=(pog,), constraints={"flood_10_or_1": flood})
    (excluded,) = run_search(AREA, layers, CFG, lambda t: parcels(), sample_zoning=sample).scored
    assert excluded.score.excluded and asked == []
    assert excluded.features.zoning is not None and excluded.features.zoning.source_id == "ru"


def test_kiug_samples_only_kept_sites_and_feeds_the_class_iii_penalty() -> None:
    from dclh_pipeline.model.features import GeomIndex, Layer
    from dclh_pipeline.model.provenance import Confidence
    from dclh_pipeline.scoring.types import Fact

    asked: list[list[str]] = []

    def sample(sites):  # type: ignore[no-untyped-def]
        asked.append([s.site_id for s in sites])
        return {s.site_id: Fact(60.0, "kiug", None, Confidence.ESTIMATED) for s in sites}, {"parcel": 9}

    result = run_search(AREA, SiteLayers(grid=grid()), CFG, lambda t: parcels(), sample_soil=sample)
    (site,) = result.scored
    assert asked == [[site.site.site_id]]
    assert site.features.soil_class_iii_pct is not None and site.features.soil_class_iii_pct.value == 60.0
    soil = next(i for i in site.score.items if i.key == "pen_soil_iii")
    assert soil.points == -CFG.penalties.soil_class_III_pct_over_30  # 60% is over the 30% threshold
    assert not site.score.excluded
    assert result.report.kiug_answers == {"parcel": 9}

    # An excluded site is not sampled, so its soil stays missing.
    asked.clear()
    flood = Layer("isok", GeomIndex([box(X0, Y0, X0 + 600, Y0 + 400)]), confidence=Confidence.VERIFIED)
    layers = SiteLayers(grid=grid(), constraints={"flood_10_or_1": flood})
    (excluded,) = run_search(AREA, layers, CFG, lambda t: parcels(), sample_soil=sample).scored
    assert excluded.score.excluded and asked == []
    assert excluded.features.soil_class_iii_pct is None


def test_a_parcel_on_a_powiat_border_is_searched_by_one_powiat_only() -> None:
    # One 20 ha parcel straddles the border x = X0 + 300. Its representative point is west of it. Both
    # powiats' seeds touch it, but it may become a site in one run only: `site_id` is the primary key of
    # `sites`, so the same parcel set in two powiats made the nightly write fail.
    straddler = gpd.GeoDataFrame(
        {"parcel_id": ["border"]}, geometry=[box(X0, Y0, X0 + 500, Y0 + 400)], crs=2180
    )
    west = box(X0 - 20_000, Y0 - 20_000, X0 + 300, Y0 + 20_000)
    east = box(X0 + 300, Y0 - 20_000, X0 + 20_000, Y0 + 20_000)

    in_west = run_search(west, SiteLayers(grid=grid()), CFG, lambda tiles: straddler)
    in_east = run_search(east, SiteLayers(grid=grid()), CFG, lambda tiles: straddler)

    assert [s.site.parcel_ids for s in in_west.scored] == [("border",)]
    assert in_east.scored == []


def test_forest_triggers_its_hard_filter_only_on_the_forest_share() -> None:
    # Forest covers 640 × 400 m of the 800 × 400 m site (80%): 6.4 ha left, under 10 ha, so excluded.
    from dclh_pipeline.model.features import GeomIndex, Layer
    from dclh_pipeline.model.provenance import Confidence

    forest = Layer("bdot10k", GeomIndex([box(X0, Y0, X0 + 640, Y0 + 400)]), confidence=Confidence.VERIFIED)
    (site,) = run_search(
        AREA, SiteLayers(grid=grid(), constraints={"forest": forest}), CFG, lambda t: parcels()
    ).scored
    assert site.features.forest_pct is not None and site.features.forest_pct.value == pytest.approx(80.0)
    assert {e.key for e in site.score.exclusions} == {"forest_pct_over"}


def test_forest_that_leaves_enough_land_does_not_exclude() -> None:
    # Forest covers 160 × 400 m of the 800 × 400 m site (20%): 25.6 ha are left, so the site stays.
    from dclh_pipeline.model.features import GeomIndex, Layer
    from dclh_pipeline.model.provenance import Confidence

    forest = Layer("bdot10k", GeomIndex([box(X0, Y0, X0 + 160, Y0 + 400)]), confidence=Confidence.VERIFIED)
    (site,) = run_search(
        AREA, SiteLayers(grid=grid(), constraints={"forest": forest}), CFG, lambda t: parcels()
    ).scored
    assert site.features.forest_pct is not None and site.features.forest_pct.value == pytest.approx(20.0)
    assert "forest_pct_over" not in {e.key for e in site.score.exclusions}


def test_small_lots_dropped_before_clustering_count_as_expansion_land() -> None:
    rows = [
        ("field", box(X0, Y0, X0 + 400, Y0 + 400)),  # 16 ha site
        ("lot", box(X0 + 410, Y0, X0 + 460, Y0 + 100)),  # 0.5 ha, 10 m away: under min_parcel_ha
        ("far-lot", box(X0 + 600, Y0, X0 + 650, Y0 + 100)),  # 0.5 ha, 200 m away
    ]
    frame = gpd.GeoDataFrame({"parcel_id": [r[0] for r in rows]}, geometry=[r[1] for r in rows], crs=2180)
    # The two lots are also small plots near the GPZ; this test is about the 16 ha site.
    (site,) = [
        s
        for s in run_search(AREA, SiteLayers(grid=grid()), CFG, lambda tiles: frame).scored
        if s.kind == "standard"
    ]
    fact = site.features.expansion_ha
    assert fact is not None and fact.value == pytest.approx(0.5)
    assert fact.source_id == "egib" and fact.confidence == "verified"
    item = next(i for i in site.score.items if i.key == "land_expansion")
    assert item.points > 0 and "0,5 ha" in item.explanation_pl


# --------------------------------------------------------------------------- small plots (up to 2 ha)


def two_line_grid():
    """The GPZ of `grid()` with a second 110 kV line, so it is N-1: a plot within 1 km of it is "strong"."""
    return build_grid_index(
        [Substation(1, SubstationClass.GPZ_110_SN, (110_000, 15_000), Point(X0 + 900, Y0 + 200))],
        [
            Line(10, 110_000, LineString([(X0 + 1_000, Y0 - 5_000), (X0 + 1_000, Y0 + 5_000)])),
            Line(11, 110_000, LineString([(X0 - 5_000, Y0 + 1_000), (X0 + 5_000, Y0 + 1_000)])),
        ],
    )


def plots() -> gpd.GeoDataFrame:
    rows = [
        ("plot-near", box(X0 + 500, Y0 - 300, X0 + 600, Y0 - 150)),  # 1.5 ha, ~0.5 km from the GPZ
        ("plot-tiny", box(X0 + 700, Y0 - 300, X0 + 750, Y0 - 250)),  # 0.25 ha: under small.ha_min
        ("plot-big", box(X0 + 400, Y0 - 900, X0 + 600, Y0 - 750)),  # 3 ha: over small.ha_max, under 10 ha
        ("plot-far", box(X0 + 3_000, Y0 - 3_000, X0 + 3_100, Y0 - 2_850)),  # 1.5 ha, 2 km from the line
    ]
    return gpd.GeoDataFrame({"parcel_id": [r[0] for r in rows]}, geometry=[r[1] for r in rows], crs=2180)


def test_small_plots_near_the_grid_are_kept_with_their_tier() -> None:
    from dclh_pipeline.scoring.grid60 import Grid60Tier

    result = run_search(AREA, SiteLayers(grid=two_line_grid()), CFG, lambda tiles: plots())
    (plot,) = result.scored
    assert plot.kind == "small" and plot.site.parcel_ids == ("plot-near",)
    assert plot.grid60 is not None and plot.grid60.value is Grid60Tier.STRONG
    assert plot.site.area_ha == pytest.approx(1.5)
    # The 10 ha minimum and the "below 60 MW" flag are for standard sites, not for small plots.
    assert not plot.score.excluded
    assert not any("poniżej minimum" in f for f in plot.score.flags_pl)
    report = result.report
    assert (report.small_candidates, report.small_kept, report.small_strong) == (1, 1, 1)


def test_one_line_near_the_gpz_is_only_possible() -> None:
    from dclh_pipeline.scoring.grid60 import Grid60Tier

    (plot,) = run_search(AREA, SiteLayers(grid=grid()), CFG, lambda tiles: plots()).scored
    assert plot.grid60 is not None and plot.grid60.value is Grid60Tier.POSSIBLE


def test_a_parcel_of_a_standard_site_is_not_also_a_small_plot() -> None:
    rows = [
        ("field", box(X0, Y0, X0 + 400, Y0 + 400)),  # 16 ha
        ("strip", box(X0 + 400, Y0, X0 + 450, Y0 + 300)),  # 1.5 ha, touches the field: part of the site
    ]
    frame = gpd.GeoDataFrame({"parcel_id": [r[0] for r in rows]}, geometry=[r[1] for r in rows], crs=2180)
    result = run_search(AREA, SiteLayers(grid=two_line_grid()), CFG, lambda tiles: frame)
    assert [(s.kind, s.site.parcel_ids) for s in result.scored] == [("standard", ("field", "strip"))]


def test_hard_filters_still_apply_to_small_plots() -> None:
    from dclh_pipeline.model.features import GeomIndex, Layer
    from dclh_pipeline.model.provenance import Confidence

    # The flood zone covers all but 0.3 ha of the 1.5 ha plot: under small.ha_min (0.5 ha).
    flood = Layer(
        "isok", GeomIndex([box(X0 + 500, Y0 - 300, X0 + 580, Y0 - 150)]), confidence=Confidence.VERIFIED
    )
    layers = SiteLayers(grid=two_line_grid(), constraints={"flood_10_or_1": flood})
    (plot,) = run_search(AREA, layers, CFG, lambda tiles: plots()).scored
    assert plot.kind == "small" and plot.score.excluded


def test_kimpzp_samples_strong_small_plots_but_not_possible_ones() -> None:
    from dclh_pipeline.model.features import ZoningLayer

    asked: list[list[str]] = []

    def sample(sites):  # type: ignore[no-untyped-def]
        asked.append([s.parcel_ids[0] for s in sites])
        return ZoningLayer("kimpzp", None, ()), {}

    run_search(AREA, SiteLayers(grid=two_line_grid()), CFG, lambda t: plots(), sample_zoning=sample)
    assert asked == [["plot-near"]]
    asked.clear()
    run_search(AREA, SiteLayers(grid=grid()), CFG, lambda t: plots(), sample_zoning=sample)
    assert asked == []


def test_a_closed_window_stops_the_search_before_scoring_and_returns_nothing() -> None:
    from dclh_pipeline.search import SearchDeadlineError

    with pytest.raises(SearchDeadlineError) as raised:
        run_search(AREA, SiteLayers(grid=grid()), CFG, lambda t: parcels(), should_stop=lambda: True)
    assert raised.value.step == "cluster and score"


def test_a_window_closing_during_scoring_stops_before_sampling() -> None:
    from dclh_pipeline.search import SearchDeadlineError

    answers = iter([False, True])  # open when the parcels arrive, closed before KIMPZP and KIUG

    def sample(sites):  # type: ignore[no-untyped-def]
        raise AssertionError("must not be asked after the window closed")

    with pytest.raises(SearchDeadlineError) as raised:
        run_search(
            AREA,
            SiteLayers(grid=grid()),
            CFG,
            lambda t: parcels(),
            sample_zoning=sample,
            should_stop=lambda: next(answers),
        )
    assert raised.value.step == "KIMPZP and KIUG sampling"


def test_an_open_window_changes_nothing() -> None:
    result = run_search(AREA, SiteLayers(grid=grid()), CFG, lambda t: parcels(), should_stop=lambda: False)
    assert len(result.scored) == 1


def test_a_site_red_in_every_profile_is_not_sampled_but_one_with_only_a_zoning_gap_is() -> None:
    from dclh_pipeline.config import load_profiles
    from dclh_pipeline.model.features import GeomIndex, Layer
    from dclh_pipeline.model.provenance import Confidence

    asked: dict[str, list[str]] = {"zoning": [], "soil": []}

    def zoning(sites):  # type: ignore[no-untyped-def]
        asked["zoning"] += [s.site_id for s in sites]
        from dclh_pipeline.model.features import ZoningLayer

        return ZoningLayer("kimpzp", None, ()), {}

    def soil(sites):  # type: ignore[no-untyped-def]
        asked["soil"] += [s.site_id for s in sites]
        return {}, {}

    profiles = load_profiles()
    # Forest over the whole 32 ha site: no land left for either profile. The score keeps the site only because
    # its forest filter is in penalty mode here.
    forest = Layer("bdot10k", GeomIndex([box(X0, Y0, X0 + 800, Y0 + 400)]), confidence=Confidence.VERIFIED)
    raw = CFG.model_dump()
    raw["hard_filters"]["forest_pct_over"]["mode"] = "penalty"
    penalty_cfg = ScoringConfig.model_validate(raw)
    layers = SiteLayers(grid=grid(), constraints={"forest": forest})
    result = run_search(
        AREA,
        layers,
        penalty_cfg,
        lambda t: parcels(),
        sample_zoning=zoning,
        sample_soil=soil,
        profiles=profiles,
    )
    (site,) = result.scored
    assert not site.score.excluded
    assert asked == {"zoning": [], "soil": []}
    assert result.report.sampling_skipped == 1

    # Without the forest the site is only unknown on zoning, which sampling can settle: it is asked.
    result = run_search(
        AREA,
        SiteLayers(grid=grid()),
        CFG,
        lambda t: parcels(),
        sample_zoning=zoning,
        sample_soil=soil,
        profiles=profiles,
    )
    (site,) = result.scored
    assert asked["zoning"] == [site.site.site_id] == asked["soil"]
    assert result.report.sampling_skipped == 0


def test_the_border_clusters_are_listed_only_when_asked() -> None:
    area = box(X0, Y0, X0 + 20_000, Y0 + 20_000)

    def fetch(tiles: list[BBox]) -> gpd.GeoDataFrame:
        return parcels()

    assert run_search(area, SiteLayers(grid=grid()), CFG, fetch).border_pieces is None
    pieces = run_search(area, SiteLayers(grid=grid()), CFG, fetch, powiat="0201").border_pieces
    assert pieces is not None and all(p.geom.distance(area.boundary) <= 5 for p in pieces)
    # Both are at the southern border; the small one is no site of its own, but a neighbour may need it.
    assert sorted(p.parcel_ids for p in pieces) == [("near-a", "near-b"), ("small",)]
    nothing = run_search(area, SiteLayers(grid=grid()), CFG, lambda tiles: parcels().iloc[:0], powiat="0201")
    assert nothing.border_pieces == []
