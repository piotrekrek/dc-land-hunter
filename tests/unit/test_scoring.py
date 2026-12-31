"""Scoring engine tests (brief sections 6 and 10)."""

from __future__ import annotations

import math
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from shapely.geometry import Point

from dclh_pipeline.config import ScoringConfig, load_scoring
from dclh_pipeline.model.provenance import Confidence
from dclh_pipeline.scoring import Fact, GridBadge, SiteFeatures, ZoningKind, ramp_down, score_site
from dclh_pipeline.scoring.engine import LINE_ROUTES_LABEL, line_routes_text, with_current_wording
from dclh_pipeline.scoring.types import SiteScore
from dclh_pipeline.scoring.zones import area_zone, zoned_config

CFG = load_scoring()


def F[T](value: T, source: str = "test", conf: Confidence = Confidence.ESTIMATED) -> Fact[T]:
    return Fact(value, source, None, conf)


def full_features(**overrides: object) -> SiteFeatures:
    """A site with every input known and an ideal profile; tests override single fields."""
    base = SiteFeatures(
        area_ha=F(20.0), compactness=F(0.8), parcel_count=F(3), expansion_ha=F(10.0),
        dist_line110_km=F(0.5), dist_gpz110_km=F(1.0), dist_node_220_400_km=F(10.0),
        independent_110_lines_near=F(2), dist_pse_planned_station_km=F(10.0), closed_switchyard_nearby=F(False),
        published_gpz_headroom_mw=F(5.0, conf=Confidence.VERIFIED), dist_pse_odb_km=F(5.0), powered_brownfield=F(False),
        zoning=F(ZoningKind.MPZP_PRODUCTION), dist_telecom_node_km=F(1.0), dist_big_city_km=F(25.0),
        dist_heat_network_km=F(2.0), psi_aid_pts=F(3.0), dist_res_cluster_km=F(5.0), env_decision_found=F(True),
        public_seller=F(True), protected_nature_pct=F(0.0), flood_10_or_1_pct=F(0.0), flood_0_2_pct=F(0.0),
        mining_area_pct=F(0.0), mining_terrain_pct=F(0.0), deposit_overlap_pct=F(0.0), forest_pct=F(0.0), soil_class_i_ii_pct=F(0.0),
        soil_class_iii_pct=F(0.0), on_heritage_register=F(False), residential_min_m=F(800.0), residential_clear_ha=F(20.0),
        built_up_pct=F(0.0), built_free_ha=F(20.0), dist_public_road_m=F(10.0),
        landscape_park_or_ochk=F(False), gas_pipeline_zone=F(False), airport_ols=F(False),
    )  # fmt: skip
    return replace(base, **overrides)  # type: ignore[arg-type]


def item(s: SiteScore, key: str):  # type: ignore[no-untyped-def]
    return next(i for i in s.items if i.key == key)


@pytest.mark.parametrize(
    ("parcels", "expected"),
    [(1, "1 działka ewidencyjna"), (2, "2 działki ewidencyjne"), (5, "5 działek ewidencyjnych"),
     (12, "12 działek ewidencyjnych"), (22, "22 działki ewidencyjne"), (30, "30 działek ewidencyjnych")],
)  # fmt: skip
def test_the_parcel_count_is_worded_in_the_right_polish_form(parcels: int, expected: str) -> None:
    text = item(score_site(full_features(parcel_count=F(parcels)), CFG), "land_parcels").explanation_pl
    assert text.startswith(expected + " (")


ASK = " Niezależność zasilania wymaga potwierdzenia przez operatora."


@pytest.mark.parametrize(
    ("lines", "expected"),
    [
        (0, "W promieniu 3 km nie wykryto linii 110 kV."),
        (1, "W promieniu 3 km wykryto 1 trasę linii 110 kV."),
        (2, "W promieniu 3 km wykryto 2 trasy linii 110 kV." + ASK),
        (5, "W promieniu 3 km wykryto 5 tras linii 110 kV." + ASK),
        (65, "W promieniu 3 km wykryto 65 tras linii 110 kV." + ASK),
    ],
)
def test_the_line_count_says_routes_on_a_map_not_independent_supply(lines: int, expected: str) -> None:
    n1 = item(score_site(full_features(independent_110_lines_near=F(lines)), CFG), "grid_n1")
    assert n1.explanation_pl == expected
    assert n1.label_pl == LINE_ROUTES_LABEL
    assert n1.points == (n1.max_points if lines >= 2 else 0)


def test_a_stored_line_count_gets_the_new_words_and_keeps_its_points() -> None:
    old = {
        "key": "grid_n1", "label_pl": "Dwa niezależne zasilania 110 kV", "value": 2, "points": 4.5,
        "explanation_pl": "2 niezależne linie 110 kV w promieniu 3 km (rezerwowanie N-1).",
    }  # fmt: skip
    other = {"key": "grid_node", "label_pl": "Węzeł", "value": 1, "points": 0, "explanation_pl": "x"}
    missing = old | {
        "value": None,
        "points": 0,
        "explanation_pl": "Brak danych: liczba linii 110 kV w pobliżu",
    }
    new, same, gap = with_current_wording([old, other, missing], 3)
    assert new == old | {"label_pl": LINE_ROUTES_LABEL, "explanation_pl": line_routes_text(2, 3)}
    assert same == other
    assert gap == missing | {"label_pl": LINE_ROUTES_LABEL}
    assert old["label_pl"] == "Dwa niezależne zasilania 110 kV"  # the stored dict is not changed


# --------------------------------------------------------------------------- shape and bounds


def test_ideal_site_scores_near_the_top() -> None:
    s = score_site(full_features(), CFG)
    assert not s.excluded and s.exclusions == []
    assert s.score >= 90
    assert s.completeness == 1.0
    assert s.grid_badge is GridBadge.PUBLISHED
    assert s.estimated_mw == pytest.approx(120.0)  # 20 ha x 6 MW/ha


def test_category_maxima_follow_the_weights() -> None:
    s = score_site(full_features(), CFG)
    maxima = {c.category: c.max_points for c in s.categories}
    assert maxima == {"grid": 45, "zoning": 25, "land": 15, "connectivity": 5, "bonus": 10}
    assert sum(maxima.values()) == 100


def test_items_explain_themselves() -> None:
    s = score_site(full_features(), CFG)
    for it in s.items:
        assert it.explanation_pl.strip() and it.label_pl.strip()
        if it.confidence is not Confidence.MISSING:
            assert it.source_id == "test"


def test_item_points_add_up_to_category_points_when_not_capped() -> None:
    s = score_site(
        full_features(dist_line110_km=F(2.5), dist_gpz110_km=F(7.0), powered_brownfield=F(False)), CFG
    )
    grid_items = [i for i in s.items if i.category == "grid"]
    grid = next(c for c in s.categories if c.category == "grid")
    assert sum(i.points for i in grid_items) == pytest.approx(grid.points)


def test_overflowing_category_shrinks_only_positive_items() -> None:
    s = score_site(
        full_features(closed_switchyard_nearby=F(True), powered_brownfield=F(True), dist_line110_km=F(0.0)),
        CFG,
    )
    grid_items = [i for i in s.items if i.category == "grid"]
    grid = next(c for c in s.categories if c.category == "grid")
    positives = sum(i.points for i in grid_items if i.points > 0)
    assert positives + (-CFG.grid.closed_switchyard_penalty * 45 / 100) == pytest.approx(grid.points)
    assert sum(i.points for i in grid_items) == pytest.approx(grid.points)
    assert item(s, "grid_closed").points == pytest.approx(-CFG.grid.closed_switchyard_penalty * 45 / 100)


# --------------------------------------------------------------------------- grid proximity (the 45-point category)


@pytest.mark.parametrize(
    ("line_km", "expected_fraction"),
    [(0.0, 1.0), (1.0, 1.0), (2.0, 0.5), (3.0, 0.0), (10.0, 0.0)],
)
def test_line_distance_ramp_matches_config(line_km: float, expected_fraction: float) -> None:
    assert ramp_down(line_km, CFG.grid.line110_km_full, CFG.grid.line110_km_zero) == pytest.approx(
        expected_fraction
    )


def test_proximity_uses_the_better_of_line_and_gpz() -> None:
    far_line_close_gpz = score_site(full_features(dist_line110_km=F(9.0), dist_gpz110_km=F(1.0)), CFG)
    close_line_far_gpz = score_site(full_features(dist_line110_km=F(0.5), dist_gpz110_km=F(30.0)), CFG)
    assert item(far_line_close_gpz, "grid_proximity").points == pytest.approx(
        item(close_line_far_gpz, "grid_proximity").points
    )


def _target(**over: float) -> ScoringConfig:
    return CFG.model_copy(update={"target": CFG.target.model_copy(update=over)})


def test_a_station_without_a_class_is_not_called_the_operators() -> None:
    def text_of(**kw: Any) -> str:
        score = score_site(full_features(dist_line110_km=F(0.2), dist_gpz110_km=F(1.0), **kw), CFG)
        return next(i for i in score.items if i.key == "grid_proximity").explanation_pl

    assert "właściciel nieustalony" in text_of() and "GPZ operatora" not in text_of()
    assert "GPZ operatora 110 kV: 1,0 km" in text_of(dist_gpz110_operator_km=F(1.0))


def test_big_land_is_a_60_mw_project_with_spare_land_not_a_large_campus() -> None:
    for ha in (40.0, 41.0):
        s = score_site(full_features(area_ha=F(ha)), CFG)
        assert s.estimated_mw == pytest.approx(ha * 6)
        assert s.project_mw == pytest.approx(60.0)
        assert s.spare_ha == pytest.approx(ha - 10.0)
        assert not s.large_campus and not any("Duży kampus" in x for x in s.flags_pl)
        assert (
            item(s, "grid_node").max_points == item(score_site(full_features(), CFG), "grid_node").max_points
        )


def test_small_site_project_is_its_land_capacity() -> None:
    s = score_site(full_features(area_ha=F(8.0)), CFG)
    assert s.project_mw == pytest.approx(48.0) and s.spare_ha == 0.0


def test_spare_land_adds_to_the_expansion_reserve_once() -> None:
    plain = score_site(full_features(area_ha=F(10.0), expansion_ha=F(5.0)), CFG)
    spare = score_site(full_features(area_ha=F(20.0), expansion_ha=F(5.0)), CFG)  # 10 ha spare
    assert item(plain, "land_expansion").value == pytest.approx(5.0)
    assert item(spare, "land_expansion").value == pytest.approx(15.0)
    assert "własnego terenu" in item(spare, "land_expansion").explanation_pl
    only_spare = score_site(full_features(area_ha=F(20.0), expansion_ha=None), CFG)
    assert item(only_spare, "land_expansion").value == pytest.approx(10.0)


def test_target_above_large_campus_brings_the_flag_back() -> None:
    cfg = _target(target_mw=200.0)
    s = score_site(full_features(area_ha=F(40.0)), cfg)
    assert s.project_mw == pytest.approx(200.0) and s.spare_ha == pytest.approx(40 - 200 / 6)
    assert s.large_campus and any("Duży kampus" in x for x in s.flags_pl)


def test_target_mw_below_mw_min_is_rejected() -> None:
    with pytest.raises(ValueError, match="target_mw"):
        CFG.target.__class__(**{**CFG.target.model_dump(), "target_mw": 10.0})


def test_large_campus_needs_a_node() -> None:
    cfg = _target(target_mw=240.0)
    big_with_node = score_site(full_features(area_ha=F(40.0)), cfg)  # 240 MW
    big_without = score_site(full_features(area_ha=F(40.0), dist_node_220_400_km=F(60.0)), cfg)
    assert big_with_node.large_campus and any("Duży kampus" in x for x in big_with_node.flags_pl)
    assert (
        item(big_with_node, "grid_node").max_points
        > item(score_site(full_features(), CFG), "grid_node").max_points
    )
    assert big_with_node.score - big_without.score > 5
    assert "poważna słabość" in item(big_without, "grid_node").explanation_pl


def test_closed_switchyard_penalty_is_small_and_names_bay_sharing() -> None:
    assert CFG.grid.closed_switchyard_penalty == 5
    closed = score_site(full_features(closed_switchyard_nearby=F(True)), CFG)
    assert "współdzieli pola" in item(closed, "grid_closed").explanation_pl


def test_closed_switchyard_is_a_penalty() -> None:
    clean = score_site(full_features(), CFG)
    closed = score_site(full_features(closed_switchyard_nearby=F(True)), CFG)
    assert closed.score < clean.score
    assert item(closed, "grid_closed").points == pytest.approx(-CFG.grid.closed_switchyard_penalty * 45 / 100)


def test_powered_brownfield_adds_points() -> None:
    base = full_features(dist_line110_km=F(2.5), dist_gpz110_km=F(7.0))
    assert score_site(replace(base, powered_brownfield=F(True)), CFG).score > score_site(base, CFG).score


def test_headroom_text_says_loads_and_estimate() -> None:
    """B1: the DSO tables are load tables; the text says so and calls the value the operator's estimate."""
    why = item(
        score_site(full_features(published_gpz_headroom_mw=F(16.0, "tauron")), CFG), "grid_headroom"
    ).explanation_pl
    assert "mocy odbiorczej (dla odbiorców, nie dla źródeł)" in why
    assert "szacunek" in why
    assert "Enea" not in why


@pytest.mark.parametrize(("mw", "share"), [(0.0, 0.0), (16.0, 16 / 60), (60.0, 1.0), (200.0, 1.0)])
def test_headroom_points_scale_to_target(mw: float, share: float) -> None:
    """C4: the item earns MW / target_mw of its points, capped at full credit."""
    headroom = item(
        score_site(full_features(published_gpz_headroom_mw=F(mw, "tauron")), CFG), "grid_headroom"
    )
    assert headroom.points == pytest.approx(headroom.max_points * share)


@pytest.mark.parametrize("mw", [16.0, 0.0])
def test_headroom_text_enea_is_mv_lv_only(mw: float) -> None:
    """Enea's map covers MV/LV customers only, so the item must not read as 110 kV capacity."""
    headroom = item(score_site(full_features(published_gpz_headroom_mw=F(mw, "enea")), CFG), "grid_headroom")
    assert headroom.explanation_pl.endswith(
        "Enea podaje moc tylko dla odbiorców SN/nN, nie dla przyłączy 110 kV."
    )
    assert (headroom.points > 0) == (mw > 0)  # wording only: points are unchanged


def test_grid_badge() -> None:
    assert score_site(full_features(), CFG).grid_badge is GridBadge.PUBLISHED
    assert score_site(full_features(published_gpz_headroom_mw=None), CFG).grid_badge is GridBadge.PROXY
    none = score_site(
        full_features(
            published_gpz_headroom_mw=None,
            dist_line110_km=None,
            dist_gpz110_km=None,
            dist_node_220_400_km=None,
        ),
        CFG,
    )
    assert none.grid_badge is GridBadge.NONE


# --------------------------------------------------------------------------- zoning


@pytest.mark.parametrize(
    ("kind", "expected"),
    [
        (ZoningKind.MPZP_PRODUCTION, 25.0),
        (ZoningKind.PLAN_OGOLNY_SG, 20.0),
        (ZoningKind.PROCEDURE_IN_PROGRESS, 12.5),
        (ZoningKind.UNKNOWN, 7.5),
        (ZoningKind.OTHER, 0.0),
    ],
)
def test_zoning_points_scale_by_weight(kind: ZoningKind, expected: float) -> None:
    assert item(score_site(full_features(zoning=F(kind)), CFG), "zoning").points == pytest.approx(expected)


def test_an_unknown_zoning_names_no_source_even_when_the_fact_came_from_an_industrial_area() -> None:
    # The zoning fact of a site inside an OSM industrial area is UNKNOWN with the industrial layer as its source.
    # Nothing there says what the land is zoned for, so the card must not print "źródło: osm_power".
    industrial = Fact(
        ZoningKind.UNKNOWN, "osm_power", datetime(2026, 10, 12, tzinfo=UTC), Confidence.ESTIMATED
    )
    z = item(score_site(full_features(zoning=industrial), CFG), "zoning")
    assert z.confidence is Confidence.MISSING and z.source_id is None and z.as_of is None
    known = Fact(ZoningKind.MPZP_PRODUCTION, "ru", datetime(2026, 10, 12, tzinfo=UTC), Confidence.VERIFIED)
    k = item(score_site(full_features(zoning=known), CFG), "zoning")
    assert k.source_id == "ru" and k.as_of is not None  # a known zoning keeps its source


def test_no_plan_is_unknown_not_bad() -> None:
    unknown = score_site(full_features(zoning=None), CFG)
    other = score_site(full_features(zoning=F(ZoningKind.OTHER)), CFG)
    z = item(unknown, "zoning")
    assert z.confidence is Confidence.MISSING
    assert z.points == pytest.approx(7.5)  # config: unknown = 30
    assert unknown.score > other.score  # a missing plan must not rank below a known non-industrial plan
    assert z.upside_points == pytest.approx(25.0)
    assert "„nieznane”, nie „złe”" in z.explanation_pl
    assert "30% maksymalnej punktacji" in z.explanation_pl


# --------------------------------------------------------------------------- land


def test_size_ideal_band_beats_oversized() -> None:
    ideal = item(score_site(full_features(area_ha=F(20.0)), CFG), "land_size").points
    big = item(score_site(full_features(area_ha=F(60.0)), CFG), "land_size").points
    huge = score_site(full_features(area_ha=F(120.0)), CFG)
    assert ideal > big > item(huge, "land_size").points
    assert huge.split_suggested and any("do podziału" in x for x in huge.flags_pl)


def test_fewer_parcels_score_higher() -> None:
    few = item(score_site(full_features(parcel_count=F(3)), CFG), "land_parcels").points
    many = item(score_site(full_features(parcel_count=F(15)), CFG), "land_parcels").points
    lots = item(score_site(full_features(parcel_count=F(40)), CFG), "land_parcels").points
    assert few > many > lots == 0.0


def test_compactness_below_minimum_scores_zero() -> None:
    assert item(score_site(full_features(compactness=F(0.2)), CFG), "land_compactness").points == 0.0
    assert item(score_site(full_features(compactness=F(1.0)), CFG), "land_compactness").points > 0


def test_estimated_power_below_minimum_is_flagged() -> None:
    s = score_site(full_features(area_ha=F(8.0)), CFG)  # 48 MW
    assert any("poniżej minimum" in x for x in s.flags_pl)


# --------------------------------------------------------------------------- bonus and penalties


def test_bonus_is_capped_at_its_weight() -> None:
    s = score_site(full_features(), CFG)  # heat 3 + psi 3 + res 2 + env 3 + seller 2 = 13 > 10
    bonus = next(c for c in s.categories if c.category == "bonus")
    assert bonus.points == pytest.approx(10.0)
    assert sum(i.points for i in s.items if i.category == "bonus") == pytest.approx(10.0)


def test_deposit_under_the_site_is_a_penalty_and_cancels_psi() -> None:
    clean = score_site(full_features(), CFG)
    assert item(clean, "pen_mineral_deposit").points == 0
    psi_clean = item(clean, "bonus_psi").points
    assert psi_clean > 0  # scaled with the rest of the bonus category, which is capped
    on_deposit = score_site(full_features(deposit_overlap_pct=F(40.0, "midas", Confidence.VERIFIED)), CFG)
    pen = item(on_deposit, "pen_mineral_deposit")
    assert pen.points == -CFG.penalties.mineral_deposit == -8
    assert not on_deposit.excluded  # no hard filter, status E included
    psi = item(on_deposit, "bonus_psi")
    assert psi.points == 0
    assert psi.explanation_pl == (
        "Obszar złoża kopaliny — zwolnienie CIT w PSI prawdopodobnie wyłączone, do weryfikacji z KSSSE."
    )
    # The penalty; the lost PSI points are hidden here because the bonus category is capped (13 raw > 10).
    assert on_deposit.score == pytest.approx(clean.score - 8)


def test_psi_stays_when_the_switch_is_off() -> None:
    off = CFG.model_copy(update={"bonus": CFG.bonus.model_copy(update={"deposit_cancels_psi": False})})
    s = score_site(full_features(deposit_overlap_pct=F(40.0)), off)
    assert item(s, "bonus_psi").points == item(score_site(full_features(), CFG), "bonus_psi").points > 0
    assert item(s, "pen_mineral_deposit").points == -8


def test_unknown_deposit_layer_is_missing_not_clean() -> None:
    s = score_site(full_features(deposit_overlap_pct=None), CFG)
    assert item(s, "pen_mineral_deposit").confidence is Confidence.MISSING
    assert item(s, "bonus_psi").points > 0


def test_penalties_reduce_the_score() -> None:
    clean = score_site(full_features(), CFG)
    s = score_site(
        full_features(residential_min_m=F(200.0), gas_pipeline_zone=F(True), flood_0_2_pct=F(5.0)), CFG
    )
    assert clean.score - s.score == pytest.approx(10 + 5 + 10)
    assert item(s, "pen_residential").explanation_pl.startswith("Zabudowa mieszkaniowa w odległości 200 m")


def test_housing_closer_than_150_m_is_penalised_when_the_site_is_not_excluded() -> None:
    # A house on the edge of a site with 20 ha clear of housing: not excluded, but residents are a risk.
    s = score_site(full_features(residential_min_m=F(3.0)), CFG)
    assert s.exclusions == []
    assert item(s, "pen_residential").points == -10
    assert item(s, "pen_residential").explanation_pl.startswith("Zabudowa mieszkaniowa w odległości 3 m")


@pytest.mark.parametrize(("metres", "points"), [(150.0, -10), (399.0, -10), (400.0, 0), (420.0, 0)])
def test_housing_penalty_band_ends_at_400_m(metres: float, points: float) -> None:
    # TAK Partners checklist v1.6: 150-400 m is conditional (noise screens), over 400 m meets the criterion.
    s = score_site(full_features(residential_min_m=F(metres)), CFG)
    assert item(s, "pen_residential").points == points
    assert item(s, "pen_residential").label_pl == "Zabudowa mieszkaniowa do 400 m"


def test_housing_hard_filter_is_150_m() -> None:
    assert CFG.hard_filters["residential_within_m"].threshold_m == 150
    s = score_site(full_features(residential_min_m=F(120.0), residential_clear_ha=F(9.0)), CFG)
    assert [e.key for e in s.exclusions] == ["residential_within_m"]
    assert "dalej niż 150 m" in s.exclusions[0].reason_pl


def test_housing_costs_points_once_when_the_hard_filter_fires() -> None:
    clean = score_site(full_features(), CFG)
    s = score_site(full_features(residential_min_m=F(120.0), residential_clear_ha=F(9.0)), CFG)
    assert item(s, "pen_residential").points == 0
    assert clean.score - s.score == pytest.approx(CFG.hard_filters["residential_within_m"].penalty_points)


def test_soil_class_iii_threshold() -> None:
    assert item(score_site(full_features(soil_class_iii_pct=F(30.0)), CFG), "pen_soil_iii").points == 0
    assert item(score_site(full_features(soil_class_iii_pct=F(31.0)), CFG), "pen_soil_iii").points == -8


# --------------------------------------------------------------------------- hard filters


@pytest.mark.parametrize(
    ("override", "key", "reason_fragment"),
    [
        (dict(area_ha=F(9.5)), "area_below_min", "za mała powierzchnia"),
        # 60% of the 20 ha site leaves 8 ha, under the 10 ha minimum.
        (dict(protected_nature_pct=F(60.0)), "protected_nature_pct_over", "Natura 2000"),
        (dict(flood_10_or_1_pct=F(60.0)), "flood_10_or_1_pct", "strefa zalewowa"),
        (dict(mining_area_pct=F(60.0)), "mining_area_active", "obszar górniczy"),
        (dict(forest_pct=F(60.0)), "forest_pct_over", "las"),
        (dict(soil_class_i_ii_pct=F(31.0)), "soil_class_I_II_pct_over", "gleby klas I–II"),
        (dict(on_heritage_register=F(True)), "heritage_register", "rejestrze zabytków"),
        (
            dict(residential_min_m=F(5.0), residential_clear_ha=F(9.5)),
            "residential_within_m",
            "zabudowa mieszkaniowa",
        ),
    ],
)
def test_each_hard_filter_fires_with_a_reason_in_its_configured_mode(
    override: dict[str, object], key: str, reason_fragment: str
) -> None:
    s = score_site(full_features(**override), CFG)
    assert [e.key for e in s.exclusions] == [key]
    assert reason_fragment in s.exclusions[0].reason_pl
    assert s.excluded is (CFG.hard_filters[key].mode == "exclude")
    assert s.score > 0  # an excluded site is still scored, so the list can show why it was excluded


def test_only_flood_nature_and_mining_exclude_the_rest_are_red_flags() -> None:
    """TAK rule (owner, 16.12.2026): no automatic exclusion except the three key criteria."""
    modes = {k: f.mode for k, f in CFG.hard_filters.items()}
    assert {k for k, m in modes.items() if m == "exclude"} == {
        "flood_10_or_1_pct",
        "protected_nature_pct_over",
        "mining_area_active",
    }
    assert all(f.penalty_points > 0 for f in CFG.hard_filters.values())


@pytest.mark.parametrize(
    "override",
    [
        dict(area_ha=F(10.0)),  # exactly the minimum is allowed
        dict(protected_nature_pct=F(0.5)),  # 0.1 ha of 20 ha, but not over 0.5%: a geometry sliver
        dict(forest_pct=F(30.0)),
        dict(soil_class_i_ii_pct=F(30.0)),
        dict(residential_min_m=F(100.0)),
        dict(residential_min_m=F(0.0), residential_clear_ha=F(10.0)),  # a house on the edge, 10 ha clear
    ],
)
def test_thresholds_are_inclusive_on_the_safe_side(override: dict[str, object]) -> None:
    assert score_site(full_features(**override), CFG).exclusions == []


@pytest.mark.parametrize(
    "override",
    [
        dict(area_ha=F(13.3), forest_pct=F(9.0)),  # Włocławek, 16.12.2026: 1.2 ha of forest, 12.1 ha left
        dict(area_ha=F(20.0), flood_10_or_1_pct=F(5.0)),
        dict(area_ha=F(20.0), flood_10_or_1_pct=F(25.0), mining_area_pct=F(25.0)),  # exactly 10 ha left
        dict(area_ha=F(10.0), forest_pct=F(0.5)),  # 0.05 ha: a parcel-outline seam, not forest
    ],
)
def test_an_overlap_that_leaves_the_minimum_is_built_around(override: dict[str, object]) -> None:
    assert score_site(full_features(**override), CFG).exclusions == []


def test_overlaps_add_up_against_the_net_area() -> None:
    # 30% forest and 30% flood zone on 20 ha: each alone leaves 14 ha, together only 8 ha.
    s = score_site(full_features(forest_pct=F(30.0), flood_10_or_1_pct=F(30.0)), CFG)
    assert s.excluded
    assert {e.key for e in s.exclusions} == {"forest_pct_over", "flood_10_or_1_pct"}
    assert all("zostaje 8,0 ha (< 10 ha)" in e.reason_pl for e in s.exclusions)


@pytest.mark.parametrize(
    ("area", "pct"),
    [
        (50.0, 2.0),  # 1 ha of 50 ha: 49 ha left, still excluded (TAK Partners, 16.12.2026)
        (20.0, 0.6),  # 0.12 ha: just past both sliver limits
        (200.0, 15.0),  # a large site is not built around either
    ],
)
def test_any_nature_overlap_past_a_sliver_excludes(area: float, pct: float) -> None:
    s = score_site(full_features(area_ha=F(area), protected_nature_pct=F(pct)), CFG)
    assert [e.key for e in s.exclusions] == ["protected_nature_pct_over"]
    assert "wyklucza każde nakładanie się" in s.exclusions[0].reason_pl


@pytest.mark.parametrize(
    ("area", "pct"),
    [
        (10.0, 0.9),  # 0.09 ha: under 0.1 ha
        (100.0, 0.5),  # 0.5 ha, but not over 0.5% of the site
    ],
)
def test_a_nature_sliver_does_not_exclude(area: float, pct: float) -> None:
    assert not score_site(full_features(area_ha=F(area), protected_nature_pct=F(pct)), CFG).excluded


def test_nature_on_a_site_of_unknown_area_decides_on_the_share() -> None:
    s = score_site(full_features(area_ha=None, protected_nature_pct=F(1.0)), CFG)
    assert "protected_nature_pct_over" in {e.key for e in s.exclusions}


def test_small_site_is_red_flagged_for_size() -> None:
    """The brief's golden set: Data4 Jawczyce, Atman Duchnice and Switch Mory are under 10 ha."""
    s = score_site(full_features(area_ha=F(4.5)), CFG)
    assert not s.excluded and "za mała powierzchnia" in s.exclusions[0].reason_pl
    assert s.score == pytest.approx(
        score_site(full_features(area_ha=F(4.5)), _all_exclude()).score
        - CFG.hard_filters["area_below_min"].penalty_points
    )


def _all_exclude() -> ScoringConfig:
    raw = CFG.model_dump()
    for spec in raw["hard_filters"].values():
        spec["mode"] = "exclude"
    return ScoringConfig.model_validate(raw)


def test_exclude_mode_still_excludes_when_configured() -> None:
    s = score_site(full_features(forest_pct=F(60.0)), _all_exclude())
    assert s.excluded and [e.mode for e in s.exclusions] == ["exclude"]


def test_penalty_mode_subtracts_instead_of_excluding() -> None:
    raw = CFG.model_dump()
    raw["hard_filters"]["forest_pct_over"]["mode"] = "penalty"
    raw["hard_filters"]["forest_pct_over"]["penalty_points"] = 12
    cfg = ScoringConfig.model_validate(raw)
    clean = score_site(full_features(), cfg)
    forest = score_site(full_features(forest_pct=F(60.0)), cfg)
    assert not forest.excluded
    assert clean.score - forest.score == pytest.approx(12)


def test_missing_constraint_data_never_excludes() -> None:
    s = score_site(full_features(forest_pct=None, flood_10_or_1_pct=None, on_heritage_register=None), CFG)
    assert s.exclusions == []
    assert s.completeness < 1.0


# --------------------------------------------------------------------------- missing data, completeness, upside


def test_criteria_without_a_source_change_neither_completeness_nor_upside() -> None:
    gaps = dict.fromkeys(
        ("env_decision_found", "public_seller", "soil_class_i_ii_pct", "on_heritage_register")
    )
    s = score_site(full_features(**gaps), CFG)
    assert s.completeness == 1.0
    assert s.upside_score == pytest.approx(s.score)
    assert item(s, "bonus_env").confidence is Confidence.MISSING  # still listed as not checked


def test_missing_data_scores_zero_and_shows_as_unknown() -> None:
    s = score_site(full_features(dist_telecom_node_km=None), CFG)
    it = item(s, "conn_telecom")
    assert it.points == 0 and it.confidence is Confidence.MISSING
    assert it.upside_points == pytest.approx(it.max_points)
    assert it.explanation_pl.startswith("Brak danych")


def test_completeness_drops_as_data_goes_missing_and_upside_recovers() -> None:
    complete = score_site(full_features(), CFG)
    gaps = score_site(full_features(dist_telecom_node_km=None, dist_big_city_km=None, parcel_count=None), CFG)
    assert complete.completeness == 1.0
    assert gaps.completeness < complete.completeness
    assert gaps.score < complete.score
    assert (
        gaps.upside_score >= complete.score - 1e-9
    )  # best case for the gaps is at least as good as the full data


def test_an_empty_site_is_red_flagged_and_claims_no_upside() -> None:
    """No area means the 10 ha minimum cannot be shown to hold: red flag, and upside is not 100 (it was)."""
    s = score_site(SiteFeatures(), CFG)
    assert s.completeness == 0.0
    assert s.estimated_mw is None
    assert [e.key for e in s.exclusions] == ["area_below_min"]
    assert "nieznana powierzchnia" in s.exclusions[0].reason_pl
    assert s.grid_badge is GridBadge.NONE
    assert s.score < 10 and s.upside_score == pytest.approx(s.score)


@pytest.mark.parametrize("area", [None, F(math.nan), F(math.inf)], ids=["none", "nan", "inf"])
def test_a_site_without_a_usable_area_is_red_flagged_and_not_shown_as_upside_100(
    area: Fact[float] | None,
) -> None:
    """Everything else is ideal, but with no area the upside used to reach 100. Now it equals the score."""
    s = score_site(full_features(area_ha=area), CFG)
    assert [e.key for e in s.exclusions] == ["area_below_min"]
    assert s.upside_score == pytest.approx(s.score)
    assert s.upside_score < 100
    assert s.estimated_mw is None and s.large_campus is False and s.split_suggested is False
    land = item(s, "land_size")
    assert land.confidence is Confidence.MISSING and land.points == 0
    assert not any(
        "ha to duży teren" in i.explanation_pl or "ha mieści się" in i.explanation_pl for i in s.items
    )


@pytest.mark.parametrize(
    "field", ["forest_pct", "flood_10_or_1_pct", "dist_line110_km", "residential_min_m", "compactness"]
)
def test_nan_in_a_feature_scores_exactly_like_missing(field: str) -> None:
    """NaN fails every comparison, so it must be treated as missing rather than slipping past thresholds."""
    nan = score_site(full_features(**{field: F(math.nan)}), CFG)
    missing = score_site(full_features(**{field: None}), CFG)
    assert nan.score == pytest.approx(missing.score)
    assert nan.upside_score == pytest.approx(missing.upside_score)
    assert nan.excluded == missing.excluded and nan.completeness == pytest.approx(missing.completeness)


@pytest.mark.parametrize(("area", "flagged"), [(9.999, True), (10.0, False)])
def test_minimum_area_boundary_and_the_mw_flag_never_contradict(area: float, flagged: bool) -> None:
    """9.999 ha is 59.994 MW. The flag must not print "60 MW is below the 60 MW minimum"."""
    s = score_site(full_features(area_ha=F(area)), CFG)
    assert bool(s.exclusions) is flagged
    assert not any("poniżej minimum" in flag for flag in s.flags_pl)
    if flagged:
        assert "9,999 ha < 10 ha" in s.exclusions[0].reason_pl


def test_minimum_mw_flag_prints_the_figure_it_compares() -> None:
    s = score_site(full_features(area_ha=F(9.9)), CFG)  # 59.4 MW
    assert "Szacowana moc 59,4 MW jest poniżej minimum 60 MW." in s.flags_pl


def test_no_missing_data_means_upside_equals_score() -> None:
    s = score_site(full_features(), CFG)
    assert s.upside_score == pytest.approx(s.score)


# --------------------------------------------------------------------------- properties (hypothesis)

km = st.floats(min_value=0.0, max_value=200.0, allow_nan=False)
pct = st.floats(min_value=0.0, max_value=100.0, allow_nan=False)


@settings(max_examples=150, deadline=None)
@given(near=km, extra=st.floats(min_value=0.0, max_value=100.0))
def test_a_closer_line_never_lowers_the_score(near: float, extra: float) -> None:
    closer = score_site(full_features(dist_line110_km=F(near), dist_gpz110_km=F(40.0)), CFG)
    farther = score_site(full_features(dist_line110_km=F(near + extra), dist_gpz110_km=F(40.0)), CFG)
    assert closer.score >= farther.score - 1e-9


@settings(max_examples=150, deadline=None)
@given(near=km, extra=st.floats(min_value=0.0, max_value=100.0))
def test_a_closer_gpz_never_lowers_the_score(near: float, extra: float) -> None:
    closer = score_site(full_features(dist_line110_km=F(40.0), dist_gpz110_km=F(near)), CFG)
    farther = score_site(full_features(dist_line110_km=F(40.0), dist_gpz110_km=F(near + extra)), CFG)
    assert closer.score >= farther.score - 1e-9


@settings(max_examples=100, deadline=None)
@given(near=km, extra=st.floats(min_value=0.0, max_value=100.0))
def test_closer_telecom_node_and_city_never_lower_the_score(near: float, extra: float) -> None:
    a = score_site(full_features(dist_telecom_node_km=F(near), dist_big_city_km=F(near)), CFG)
    b = score_site(full_features(dist_telecom_node_km=F(near + extra), dist_big_city_km=F(near + extra)), CFG)
    assert a.score >= b.score - 1e-9


@settings(max_examples=100, deadline=None)
@given(few=st.integers(1, 60), more=st.integers(0, 60))
def test_fewer_parcels_never_lower_the_score(few: int, more: int) -> None:
    a = score_site(full_features(parcel_count=F(few)), CFG)
    b = score_site(full_features(parcel_count=F(few + more)), CFG)
    assert a.score >= b.score - 1e-9


@settings(max_examples=100, deadline=None)
@given(c=st.floats(0.0, 1.0), d=st.floats(0.0, 1.0))
def test_better_compactness_never_lowers_the_score(c: float, d: float) -> None:
    lo, hi = sorted((c, d))
    assert (
        score_site(full_features(compactness=F(hi)), CFG).score
        >= score_site(full_features(compactness=F(lo)), CFG).score - 1e-9
    )


@settings(max_examples=100, deadline=None)
@given(a=pct, b=pct)
def test_more_flood_overlap_never_raises_the_score(a: float, b: float) -> None:
    lo, hi = sorted((a, b))
    assert (
        score_site(full_features(flood_0_2_pct=F(lo)), CFG).score
        >= score_site(full_features(flood_0_2_pct=F(hi)), CFG).score - 1e-9
    )


_opt_km = st.one_of(st.none(), km.map(F))
_opt_pct = st.one_of(st.none(), pct.map(F))
_opt_bool = st.one_of(st.none(), st.booleans().map(F))


@st.composite
def random_features(draw: st.DrawFn) -> SiteFeatures:
    return SiteFeatures(
        area_ha=draw(st.one_of(st.none(), st.floats(0.1, 500.0).map(F))),
        compactness=draw(st.one_of(st.none(), st.floats(0.0, 1.0).map(F))),
        parcel_count=draw(st.one_of(st.none(), st.integers(1, 200).map(F))),
        expansion_ha=draw(st.one_of(st.none(), st.floats(0.0, 300.0).map(F))),
        dist_line110_km=draw(_opt_km), dist_gpz110_km=draw(_opt_km), dist_node_220_400_km=draw(_opt_km),
        independent_110_lines_near=draw(st.one_of(st.none(), st.integers(0, 6).map(F))),
        dist_pse_planned_station_km=draw(_opt_km), closed_switchyard_nearby=draw(_opt_bool),
        published_gpz_headroom_mw=draw(st.one_of(st.none(), st.floats(0.0, 50.0).map(F))),
        dist_pse_odb_km=draw(_opt_km), powered_brownfield=draw(_opt_bool),
        zoning=draw(st.one_of(st.none(), st.sampled_from(list(ZoningKind)).map(F))),
        dist_telecom_node_km=draw(_opt_km), dist_big_city_km=draw(_opt_km), dist_heat_network_km=draw(_opt_km),
        psi_aid_pts=draw(st.one_of(st.none(), st.floats(0.0, 5.0).map(F))), dist_res_cluster_km=draw(_opt_km),
        env_decision_found=draw(_opt_bool), public_seller=draw(_opt_bool),
        protected_nature_pct=draw(_opt_pct), flood_10_or_1_pct=draw(_opt_pct), flood_0_2_pct=draw(_opt_pct),
        mining_area_pct=draw(_opt_pct), mining_terrain_pct=draw(_opt_pct), forest_pct=draw(_opt_pct),
        soil_class_i_ii_pct=draw(_opt_pct), soil_class_iii_pct=draw(_opt_pct), on_heritage_register=draw(_opt_bool),
        residential_min_m=draw(st.one_of(st.none(), st.floats(0.0, 3000.0).map(F))),
        residential_clear_ha=draw(st.one_of(st.none(), st.floats(0.0, 500.0).map(F))),
        landscape_park_or_ochk=draw(_opt_bool), gas_pipeline_zone=draw(_opt_bool), airport_ols=draw(_opt_bool),
    )  # fmt: skip


@settings(max_examples=300, deadline=None)
@given(features=random_features())
def test_any_site_yields_a_well_formed_score(features: SiteFeatures) -> None:
    s = score_site(features, CFG)
    assert 0.0 <= s.score <= 100.0
    assert s.score <= s.upside_score <= 100.0
    assert 0.0 <= s.completeness <= 1.0
    assert all(e.reason_pl for e in s.exclusions)
    assert all(i.explanation_pl for i in s.items)
    for c in s.categories:
        assert -1e-9 <= c.points <= c.max_points + 1e-9
        assert c.points <= c.upside_points + 1e-9


@pytest.mark.parametrize(("offset_m", "minimum", "density"), [(49999, 5, 12), (50000, 5, 12), (50001, 10, 6)])
@pytest.mark.parametrize("area", [4.999, 5.0, 9.999, 10.0])
@pytest.mark.parametrize("cover", ["clear", "forest", "flood"])
def test_standard_sites_at_the_warsaw_boundary(
    offset_m: int, minimum: int, density: int, area: float, cover: str
) -> None:
    # Freeze the EPSG:2180 centre independently of the rules under test.
    point = Point(636979 + offset_m, 486965)
    cfg = zoned_config(CFG, area_zone(CFG, point))
    features = full_features(
        area_ha=F(area),
        residential_clear_ha=F(area),
        built_free_ha=F(area),
        forest_pct=F(100.0 if cover == "forest" else 0.0),
        flood_10_or_1_pct=F(100.0 if cover == "flood" else 0.0),
    )
    result = score_site(features, cfg)
    modes = {e.key: e.mode for e in result.exclusions}
    assert result.estimated_mw == pytest.approx(area * density)
    assert result.excluded is (cover == "flood")
    if cover == "clear":
        assert ("area_below_min" in modes) is (area < minimum)
    elif cover == "forest":
        assert modes["forest_pct_over"] == "penalty"
    else:
        assert modes["flood_10_or_1_pct"] == "exclude"
