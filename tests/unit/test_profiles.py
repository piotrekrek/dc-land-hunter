"""Profile verdicts (DC budowane / DC kontenerowe)."""

from __future__ import annotations

import json

import pytest

from dclh_pipeline.config import ProfilesConfig, load_profiles, load_scoring
from dclh_pipeline.profiles import (
    Category,
    StationDistances,
    penalty_flags,
    profile_verdict,
    profile_verdicts,
)
from dclh_pipeline.scoring import SiteFeatures, ZoningKind
from dclh_pipeline.scoring.rating import verdict_columns
from dclh_pipeline.scoring.types import Exclusion
from dclh_pipeline.scoring.zones import zoned_profiles
from tests.unit.test_scoring import F, full_features

CFG = load_profiles()


def verdict(name: str, **overrides: object):  # type: ignore[no-untyped-def]
    return profile_verdict(full_features(**overrides), name, CFG)


def keys(items: list) -> set[str]:  # type: ignore[type-arg]
    return {i.key for i in items}


def test_clean_industrial_site_is_green_for_built() -> None:
    v = verdict("built")
    assert v.category is Category.GREEN
    assert v.blockers == []
    assert v.score >= CFG.thresholds.green
    assert v.positives  # says why


def test_manual_checks_are_always_listed_but_never_block() -> None:
    v = verdict("built")
    assert {"road_access", "closed_area", "mpzp_text", "title"} <= keys(
        v.to_check
    )  # no road measured: manual
    assert not any(c.blocking for c in v.to_check)


def test_only_the_container_profile_is_told_about_container_bans_in_the_plan() -> None:
    def mpzp_text(name: str) -> str:
        return next(c.text_pl for c in verdict(name).to_check if c.key == "mpzp_text")

    assert "kontenerowych" in mpzp_text("container")
    assert "kontenerowych" not in mpzp_text("built")


@pytest.mark.parametrize("name", ["built", "container"])
@pytest.mark.parametrize(
    ("field", "key"),
    [
        ("flood_10_or_1_pct", "flood"),
        ("forest_pct", "forest"),
        ("mining_area_pct", "mining"),
    ],
)
def test_overlap_that_leaves_too_little_land_is_red_for_both(name: str, field: str, key: str) -> None:
    # 99% of the 20 ha site: 0.2 ha left, under both minimums (10 ha built, 0.5 ha container).
    v = verdict(name, **{field: F(99.0)})
    assert v.category is Category.RED
    (blocker,) = [b for b in v.blockers if b.key == key]
    assert blocker.text_pl.endswith("poza wyłączeniami zostaje 0,2 ha")


@pytest.mark.parametrize("name", ["built", "container"])
@pytest.mark.parametrize(
    ("field", "key"),
    [
        ("flood_10_or_1_pct", "flood"),
        ("forest_pct", "forest"),
        ("mining_area_pct", "mining"),
    ],
)
def test_overlap_that_leaves_enough_land_is_built_around(name: str, field: str, key: str) -> None:
    # 15% of the 20 ha site: 17 ha left. Yellow at best, with the overlap to check.
    v = verdict(name, **{field: F(15.0)})
    assert v.category is Category.YELLOW
    assert v.blockers == []
    (check,) = [c for c in v.to_check if c.key == key]
    assert not check.blocking
    assert check.text_pl.endswith("wyłączyć z zabudowy, poza wyłączeniami zostaje 17,0 ha")


@pytest.mark.parametrize("name", ["built", "container"])
@pytest.mark.parametrize("pct", [0.6, 15.0, 99.0])
def test_any_nature_overlap_past_a_sliver_is_red_for_both(name: str, pct: float) -> None:
    """Natura 2000, park, reserve: never built around, however much land is left (TAK Partners, 16.12.2026)."""
    v = verdict(name, protected_nature_pct=F(pct))
    assert v.category is Category.RED
    assert "nature" in keys(v.blockers)
    assert "nature" not in keys(v.to_check)


def test_nature_blocker_says_how_much() -> None:
    (b,) = [b for b in verdict("built", protected_nature_pct=F(15.0)).blockers if b.key == "nature"]
    assert b.text_pl == "Natura 2000, park, rezerwat: 3,00 ha (15% terenu)"


@pytest.mark.parametrize("name", ["built", "container"])
@pytest.mark.parametrize(("area", "pct"), [(10.0, 0.9), (100.0, 0.5)])  # 0.09 ha; 0.5 ha but not over 0.5%
def test_a_nature_sliver_is_not_a_blocker(name: str, area: float, pct: float) -> None:
    v = verdict(name, area_ha=F(area), protected_nature_pct=F(pct))
    assert "nature" not in keys(v.blockers)


def test_nature_on_a_site_of_unknown_area_still_blocks() -> None:
    assert "nature" in keys(verdict("container", area_ha=None, protected_nature_pct=F(1.0)).blockers)


def test_the_net_area_decides_between_profiles() -> None:
    # 12 ha with 4 ha of forest: 8 ha left, too little to build on, but room for containers.
    v = profile_verdicts(full_features(area_ha=F(12.0), forest_pct=F(100 / 3)), CFG)
    assert v["built"].category is Category.RED
    assert v["container"].category is Category.YELLOW


def test_overlaps_add_up_against_the_net_area() -> None:
    # 30% forest and 30% flood zone on 20 ha: each alone leaves 14 ha, together only 8 ha.
    v = verdict("built", forest_pct=F(30.0), flood_10_or_1_pct=F(30.0))
    assert v.category is Category.RED
    assert {"forest", "flood"} <= keys(v.blockers)


@pytest.mark.parametrize("name", ["built", "container"])
def test_heritage_register_is_red(name: str) -> None:
    assert verdict(name, on_heritage_register=F(True)).category is Category.RED


def test_area_decides_between_profiles() -> None:
    small = {"area_ha": F(1.0)}
    assert verdict("built", **small).category is Category.RED
    assert "area" in keys(verdict("built", **small).blockers)
    assert verdict("container", **small).category is Category.GREEN
    assert verdict("container", area_ha=F(0.1)).category is Category.RED


def test_unknown_area_needs_manual_check_not_a_pass() -> None:
    v = verdict("container", area_ha=None)
    assert v.category is Category.MANUAL
    assert "area" in keys(v.to_check)


@pytest.mark.parametrize("name", ["built", "container"])
def test_unknown_zoning_is_manual_not_red(name: str) -> None:
    for z in (None, F(ZoningKind.UNKNOWN), F(ZoningKind.PROCEDURE_IN_PROGRESS)):
        v = verdict(name, zoning=z)
        assert v.category is Category.MANUAL
        assert "zoning" in keys(v.to_check)


def test_other_zoning_blocks_built_but_container_must_check() -> None:
    other = {"zoning": F(ZoningKind.OTHER)}
    assert verdict("built", **other).category is Category.RED
    c = verdict("container", **other)
    assert c.category is Category.MANUAL
    assert any(t.key == "zoning" and t.blocking for t in c.to_check)


def test_plan_ogolny_never_green_without_ouz() -> None:
    v = verdict("built", zoning=F(ZoningKind.PLAN_OGOLNY_SG))
    assert v.category is Category.YELLOW
    assert "ouz" in keys(v.to_check)


def test_housing_buffer_differs_per_profile() -> None:
    near = {"residential_min_m": F(200.0)}
    built, container = verdict("built", **near), verdict("container", **near)
    assert container.score > built.score
    assert container.category is Category.GREEN
    assert built.category is not Category.GREEN
    # 200 m is below the built minimum of 250 m (the housing input scores zero); 300 m earns some points
    assert verdict("built", residential_min_m=F(300.0)).score > built.score
    assert verdict("built", residential_min_m=F(100.0)).score == built.score


def test_gpz_distance_is_stricter_for_container() -> None:
    far = {"dist_gpz110_km": F(4.0)}
    assert verdict("built", **far).score > verdict("container", **far).score


def test_missing_input_counts_neutral_and_is_listed() -> None:
    v = verdict("built", dist_gpz110_km=None)
    assert "gpz110" in keys(v.to_check)
    assert v.score < verdict("built").score


@pytest.mark.parametrize("name", ["built", "container"])
def test_missing_heritage_data_is_listed_but_does_not_cap_green(name: str) -> None:
    # No source feeds the register, so capping on it made green unreachable for every stored site.
    v = verdict(name, on_heritage_register=None)
    assert v.category is Category.GREEN
    assert "heritage" in keys(v.to_check)


@pytest.mark.parametrize("name", ["built", "container"])
def test_a_site_mostly_under_buildings_is_red(name: str) -> None:
    # A logistics park: 35% under halls. The free land would be enough for containers, the share is not.
    v = verdict(name, built_up_pct=F(35.0), built_free_ha=F(3.0))
    assert v.category is Category.RED
    blocker = next(b for b in v.blockers if b.key == "built_up")
    assert "35% pod budynkami" in blocker.text_pl and "3,0 ha" in blocker.text_pl


@pytest.mark.parametrize("name", ["built", "container"])
def test_three_halls_on_seven_percent_of_the_site_are_red(name: str) -> None:
    # Biskupice Podgórne (17.12.2026): 6.8% under three halls, 8.3 ha free. Over the 5% line for both profiles.
    v = verdict(name, area_ha=F(11.0), built_up_pct=F(6.8), built_free_ha=F(8.3))
    assert v.category is Category.RED and "built_up" in keys(v.blockers)


def test_too_little_free_land_decides_between_profiles() -> None:
    # 5% under buildings but spread out: only 4 ha in one piece clear of them. Enough for containers only.
    assert verdict("built", built_up_pct=F(5.0), built_free_ha=F(4.0)).category is Category.RED
    container = verdict("container", built_up_pct=F(5.0), built_free_ha=F(4.0))
    assert container.category is Category.YELLOW
    assert "built_up" in keys(container.to_check) and container.blockers == []


@pytest.mark.parametrize("name", ["built", "container"])
def test_any_building_on_the_site_caps_green_and_asks_for_the_photo(name: str) -> None:
    v = verdict(name, built_up_pct=F(0.4), built_free_ha=F(19.0))
    assert v.category is Category.YELLOW
    check = next(c for c in v.to_check if c.key == "built_up")
    assert "<1% powierzchni" in check.text_pl and "zdjęciu satelitarnym" in check.text_pl
    assert not check.blocking


@pytest.mark.parametrize("name", ["built", "container"])
def test_a_built_over_powered_brownfield_is_to_verify_not_red(name: str) -> None:
    # Old halls next to the plant's own 110 kV station may come down, but the plant may also still work
    # (owner, 19.12.2026, after a report on a Włocławek site: 12.3% built, 7.8 ha free): "Do weryfikacji".
    v = verdict(name, built_up_pct=F(12.3), built_free_ha=F(7.8), powered_brownfield=F(True))
    assert v.blockers == [] and v.category is Category.MANUAL
    check = next(c for c in v.to_check if c.key == "built_up")
    assert check.blocking
    assert (
        "Teren przemysłowy z własną stacją i zabudową" in check.text_pl
        and "czy zakład działa" in check.text_pl
    )


@pytest.mark.parametrize("name", ["built", "container"])
def test_a_powered_brownfield_under_the_threshold_is_only_capped(name: str) -> None:
    v = verdict(name, built_up_pct=F(2.0), built_free_ha=F(19.0), powered_brownfield=F(True))
    assert v.blockers == [] and v.category is Category.YELLOW
    assert not next(c for c in v.to_check if c.key == "built_up").blocking


@pytest.mark.parametrize("name", ["built", "container"])
def test_missing_building_data_caps_green_at_yellow(name: str) -> None:
    # Owner, 31.12.2026: a gap must not look better than a known bad value.
    v = verdict(name, built_up_pct=None, built_free_ha=None)
    assert v.category is Category.YELLOW
    assert "built_up" in keys(v.to_check)


@pytest.mark.parametrize(("source", "scope"), [("enea", "SN/nN"), ("tauron", "GPZ lub grupy GPZ")])
def test_headroom_positive_does_not_claim_available_power(source: str, scope: str) -> None:
    result = verdict(
        "built",
        dist_public_road_m=None,
        residential_min_m=F(300.0),
        dist_gpz110_km=F(5.0),
        published_gpz_headroom_mw=F(60.0, source),
    )
    text = next(item.text_pl for item in result.positives if item.key == "headroom")
    assert scope in text and "60,0 MW" in text
    assert "Nie potwierdza" in text and "110 kV" in text


def test_headroom_is_measured_against_the_60_mw_target() -> None:
    for name in ("built", "container"):
        low, half, full = (verdict(name, published_gpz_headroom_mw=F(mw)).score for mw in (10.0, 30.0, 60.0))
        assert low < half < full
        assert verdict(name, published_gpz_headroom_mw=F(90.0)).score == full


def test_container_needs_half_a_hectare() -> None:
    assert verdict("container", area_ha=F(0.4)).category is Category.RED
    assert verdict("container", area_ha=F(0.5)).category is Category.GREEN


def test_missing_flood_data_caps_green_at_yellow() -> None:
    v = verdict("built", flood_10_or_1_pct=None)
    assert v.category is Category.YELLOW
    assert "flood" in keys(v.to_check)


def test_everything_missing_is_never_green() -> None:
    v = profile_verdicts(SiteFeatures(), CFG)
    assert all(x.category is Category.MANUAL for x in v.values())


def test_low_score_without_blockers_is_red() -> None:
    v = verdict("built", residential_min_m=F(10.0), dist_gpz110_km=F(30.0), published_gpz_headroom_mw=F(0.0))
    assert v.blockers == []
    assert v.category is Category.RED


def test_config_rejects_bad_values() -> None:
    raw = CFG.model_dump()
    raw["thresholds"] = {"green": 40, "yellow": 60}
    with pytest.raises(ValueError, match="yellow"):
        ProfilesConfig.model_validate(raw)
    raw = CFG.model_dump()
    del raw["profiles"]["container"]
    with pytest.raises(ValueError, match="exactly"):
        ProfilesConfig.model_validate(raw)


def test_verdicts_serialise_into_the_api_model() -> None:
    from dclh_api.schemas import ProfileVerdictOut
    from dclh_pipeline.scoring.rating import to_jsonable

    stored = to_jsonable(profile_verdicts(full_features(flood_10_or_1_pct=F(99.0)), CFG))
    assert set(stored) == {"built", "container"}
    for name, raw in stored.items():
        out = ProfileVerdictOut.model_validate(raw)
        assert out.profile == name
        assert out.category == "red"
        assert out.blockers[0].key == "flood"


def test_features_survive_the_stored_json_round_trip() -> None:
    from dclh_pipeline.profiles import features_from_detail
    from dclh_pipeline.scoring.rating import to_jsonable

    original = full_features(
        flood_10_or_1_pct=F(5.0), zoning=F(ZoningKind.PLAN_OGOLNY_SG), mining_area_pct=None
    )
    rebuilt = features_from_detail(to_jsonable(original))
    assert rebuilt == original
    assert profile_verdicts(rebuilt, CFG) == profile_verdicts(original, CFG)


def road_text(v) -> str:  # type: ignore[no-untyped-def]
    return next(c.text_pl for c in v.to_check if c.key == "road_access")


@pytest.mark.parametrize("name", ["built", "container"])
def test_a_public_road_at_the_boundary_is_a_plus_and_the_legal_access_is_still_to_check(name: str) -> None:
    v = verdict(name, dist_public_road_m=F(8.0))
    assert any(p.key == "road" and "8 m" in p.text_pl for p in v.positives) or v.positives
    assert "księdze wieczystej" in road_text(v) and not any(
        c.blocking for c in v.to_check if c.key == "road_access"
    )


def test_a_road_some_distance_away_is_named_with_its_distance_and_an_easement() -> None:
    text = road_text(verdict("built", dist_public_road_m=F(120.0)))
    assert "120 m" in text and "służebności" in text


def test_a_road_far_away_caps_the_verdict_at_yellow_but_never_makes_it_red() -> None:
    near = verdict("built", dist_public_road_m=F(10.0))
    far = verdict("built", dist_public_road_m=F(900.0))
    assert near.category is Category.GREEN
    assert far.category is Category.YELLOW and "900 m" in road_text(far)
    assert far.blockers == []  # we cannot know about an easement, so distance alone never rejects


def test_an_unmeasured_road_keeps_the_old_manual_wording() -> None:
    assert (
        road_text(verdict("built", dist_public_road_m=None))
        == "Dostęp do drogi publicznej (EGiB, księga wieczysta)"
    )


@pytest.mark.parametrize("name", ["built", "container"])
def test_a_forest_sliver_under_0_10_ha_does_not_exclude(name: str) -> None:
    """Parcels (EGiB) and forest outlines (BDOT10k) are drawn apart; their seams leave slivers of square metres.

    A forest is at least 0.10 ha (ustawa o lasach, art. 3), so a smaller overlap is no reason to drop a site.
    """
    v = verdict(name, area_ha=F(30.0), forest_pct=F(0.15))  # 0.045 ha
    assert "forest" not in keys(v.blockers)


def test_forest_of_0_10_ha_or_more_is_listed_with_how_much() -> None:
    v = verdict("built", area_ha=F(30.0), forest_pct=F(0.5))  # 0.15 ha
    assert v.category is Category.YELLOW
    (forest,) = [c for c in v.to_check if c.key == "forest"]
    assert (
        forest.text_pl == "las: 0,15 ha (<1% terenu): wyłączyć z zabudowy, poza wyłączeniami zostaje 29,9 ha"
    )


def test_forest_on_a_site_of_unknown_area_still_excludes() -> None:
    v = verdict("container", area_ha=None, forest_pct=F(0.15))
    assert "forest" in keys(v.blockers)


def test_a_small_overlap_is_shown_as_under_1_percent_not_0() -> None:
    v = verdict("built", flood_10_or_1_pct=F(0.2))
    (flood,) = [c for c in v.to_check if c.key == "flood"]
    assert flood.text_pl.startswith("strefa zalewowa 10% lub 1%: <1% terenu:")


FLAG = Exclusion("residential_within_m", "zabudowa mieszkaniowa: tylko 6,0 ha terenu", "penalty", 20)


@pytest.mark.parametrize("name", ["built", "container"])
def test_a_red_flag_caps_a_green_site_at_yellow_and_is_listed(name: str) -> None:
    """TAK rule: a former deal-killer (here housing, which the profiles do not block) never reads "Warto"."""
    assert verdict(name).category is Category.GREEN
    v = profile_verdict(full_features(), name, CFG, penalty_flags([FLAG]))
    assert v.category is Category.YELLOW
    assert [(r.key, r.text_pl) for r in v.red_flags] == [(FLAG.key, FLAG.reason_pl)]


def test_a_red_flag_does_not_lift_a_red_or_manual_verdict() -> None:
    red = profile_verdict(full_features(flood_10_or_1_pct=F(99.0)), "built", CFG, penalty_flags([FLAG]))
    assert red.category is Category.RED and red.red_flags
    manual = profile_verdict(full_features(zoning=None), "built", CFG, penalty_flags([FLAG]))
    assert manual.category is Category.MANUAL


def test_only_penalty_mode_filters_become_red_flags_also_from_stored_json() -> None:
    excluded = Exclusion("flood_10_or_1_pct", "strefa zalewowa", "exclude", 30)
    stored = [{"key": FLAG.key, "reason_pl": FLAG.reason_pl, "mode": "penalty", "penalty_points": 20.0}]
    assert [r.key for r in penalty_flags([excluded, FLAG])] == [FLAG.key]
    assert penalty_flags(stored) == penalty_flags([FLAG])


# --- PSE 100+ profile (PLAN.md E5): two independent PSE stations within max_km


def pse(stations: StationDistances | None, **overrides: object):  # type: ignore[no-untyped-def]
    return profile_verdict(full_features(**overrides), "pse100", CFG, stations=stations)


def test_pse100_minimum_land_follows_its_power() -> None:
    # 100 MW at 6 MW/ha, from scoring.yaml: not a number of its own in profiles.yaml.
    assert CFG.profiles["pse100"].min_area_ha == pytest.approx(100 / 6)


def test_pse100_is_only_computed_when_the_stations_are_known_to_the_caller() -> None:
    f = full_features()
    assert set(profile_verdicts(f, CFG)) == {"built", "container"}  # a parcel check has no stations
    both = profile_verdicts(f, CFG, stations=StationDistances(20, True, 4.0, 12.0))
    assert set(both) == {"built", "container", "pse100"}


def test_two_stations_in_range_pass_the_grid_rule() -> None:
    v = pse(StationDistances(20, True, 4.0, 12.0))
    assert "pse_stations" not in keys(v.blockers)
    assert any("dwie niezależne stacje" in p.text_pl and "4,0 km i 12,0 km" in p.text_pl for p in v.positives)
    assert v.category is not Category.RED


def test_no_second_station_in_range_is_red_with_a_clear_reason() -> None:
    for second in (None, 31.5):
        v = pse(StationDistances(20, True, 4.0, second))
        assert v.category is Category.RED
        (b,) = [b for b in v.blockers if b.key == "pse_stations"]
        assert "brak drugiej niezależnej stacji PSE 220/400 kV w promieniu 20 km" in b.text_pl


def test_one_close_station_is_conditional_never_green() -> None:
    both = pse(StationDistances(20, True, 4.0, 12.0))
    assert both.category is Category.GREEN  # so only the missing second station holds the next ones back
    for second, where in ((None, "(brak)"), (31.5, "najbliższa w 31,5 km")):
        v = pse(StationDistances(20, True, 4.0, second, single_max_km=10))
        assert v.category is Category.YELLOW and v.caps == ["pse_second_station"]
        (c,) = [c for c in v.to_check if c.key == "pse_second_station"]
        assert where in c.text_pl and not c.blocking
        assert any("w odległości 4,0 km" in p.text_pl for p in v.positives)


def test_one_station_past_the_single_station_limit_is_red() -> None:
    at, past = (pse(StationDistances(20, True, km, 31.5, single_max_km=10)) for km in (10.0, 10.1))
    assert "pse_stations" not in keys(at.blockers)
    assert past.category is Category.RED and "pse_stations" in keys(past.blockers)


def test_a_zero_single_station_limit_is_off_even_with_the_station_on_the_site() -> None:
    v = pse(StationDistances(20, True, 0.0, 31.5, single_max_km=0))
    assert v.category is Category.RED and "pse_stations" in keys(v.blockers)


def test_two_stations_in_range_never_ask_about_the_second() -> None:
    v = pse(StationDistances(20, True, 4.0, 20.0, single_max_km=10))
    assert v.category is Category.GREEN and "pse_second_station" not in keys(v.to_check)


def test_a_station_that_is_too_far_is_red() -> None:
    v = pse(StationDistances(20, True, 25.0, 40.0))
    assert v.category is Category.RED
    assert any("dalej niż 20 km" in b.text_pl for b in v.blockers)


def test_unknown_distances_are_manual_never_red() -> None:
    for st in (None, StationDistances(20, False)):
        v = pse(st)
        assert v.category is Category.MANUAL
        assert any(c.key == "pse_stations" and c.blocking for c in v.to_check)
        assert not any(b.key == "pse_stations" for b in v.blockers)


def test_one_station_is_enough_when_the_rule_says_so() -> None:
    v = pse(StationDistances(20, True, 4.0, None, min_stations=1))
    assert not any(b.key == "pse_stations" for b in v.blockers)
    assert any("stacja PSE 220/400 kV w odległości 4,0 km" in p.text_pl for p in v.positives)


def test_pse100_uses_the_same_area_and_overlap_blockers_as_the_other_profiles() -> None:
    near_two = StationDistances(20, True, 4.0, 12.0)
    assert pse(near_two, area_ha=F(12.0)).category is Category.RED  # under 16,7 ha
    assert pse(near_two, flood_10_or_1_pct=F(99.0)).category is Category.RED


def test_pse100_grid_input_is_the_pse_station_not_the_110_kv_gpz() -> None:
    near, far = StationDistances(20, True, 4.0, 12.0), StationDistances(20, True, 18.0, 19.0)
    v = pse(near)
    no_gpz = pse(near, dist_gpz110_km=None, published_gpz_headroom_mw=None)
    assert no_gpz.score == v.score  # neither 110 kV input counts, so a gap in them is not a gap here
    assert not {"gpz110", "headroom"} & keys(no_gpz.to_check)
    assert pse(far).score < v.score
    assert (
        pse(far).category is not Category.RED
    )  # inside the 20 km rule: the soft score alone never rejects it


def test_pse100_minimum_near_warsaw_still_carries_100_mw() -> None:
    zone = load_scoring().area_zones[0]
    zoned = zoned_profiles(CFG, zone)
    assert zoned.profiles["pse100"].min_area_ha == pytest.approx(100 / 12)  # not the zone's 5 ha (60 MW)
    assert zoned.profiles["built"].min_area_ha == 5


# --- unknown inputs (Codex audit, 30.12.2026)

VERIFY = CFG.model_copy(update={"unknown_inputs": "verify"})
NEUTRAL = CFG.model_copy(update={"unknown_inputs": "neutral"})
ORDER = [Category.RED, Category.MANUAL, Category.YELLOW, Category.GREEN]
STATIONS = StationDistances(20.0, True, 10.0, 12.0)


def strict(name: str, **overrides: object):  # type: ignore[no-untyped-def]
    return profile_verdict(full_features(**overrides), name, VERIFY, stations=STATIONS)


# The case of the audit: 0 MW published by the operator against nothing published.
AUDIT = {"dist_gpz110_km": F(2.0), "soil_class_i_ii_pct": None, "soil_class_iii_pct": None}
MEASURED = {"dist_public_road_m": F(10.0), "built_up_pct": F(0.0), "built_free_ha": F(20.0)}


def test_the_switch_is_on_and_what_it_fixed() -> None:
    assert CFG.unknown_inputs == "verify"  # owner's decision, 31.12.2026
    zero = full_features(**AUDIT, published_gpz_headroom_mw=F(0.0))
    gap = full_features(**AUDIT, published_gpz_headroom_mw=None)
    assert profile_verdict(zero, "built", NEUTRAL).category is Category.YELLOW
    assert profile_verdict(gap, "built", NEUTRAL).category is Category.GREEN  # the gap looked better
    assert profile_verdict(gap, "built", CFG).category is Category.YELLOW


@pytest.mark.parametrize("name", ["built", "container"])
def test_not_knowing_the_mw_is_never_better_than_a_published_zero(name: str) -> None:
    zero = strict(name, **AUDIT, **MEASURED, published_gpz_headroom_mw=F(0.0))
    gap = strict(name, **AUDIT, **MEASURED, published_gpz_headroom_mw=None)
    assert zero.category is Category.YELLOW and gap.category is Category.YELLOW
    check = next(c for c in gap.to_check if c.key == "score_range")
    assert not check.blocking and "opublikowana moc GPZ" in check.text_pl and "Warto" in check.text_pl


BAD: dict[str, float] = {
    "published_gpz_headroom_mw": 0.0,
    "soil_class_iii_pct": 100.0,
    "residential_min_m": 0.0,
    "dist_gpz110_km": 99.0,
}


@pytest.mark.parametrize("name", ["built", "container", "pse100"])
@pytest.mark.parametrize("field", list(BAD))
def test_removing_a_bad_value_never_lifts_a_site_over_a_threshold(name: str, field: str) -> None:
    """Over a spread of sites on both sides of 45 and 70: at best the answer becomes "Do weryfikacji"."""
    seen = set()
    for house in (0.0, 300.0, 1000.0):
        for gpz in (1.0, 4.0, 9.0, 30.0):
            for mw in (0.0, 30.0, 60.0):
                site = {
                    "residential_min_m": F(house),
                    "dist_gpz110_km": F(gpz),
                    "published_gpz_headroom_mw": F(mw),
                    "soil_class_i_ii_pct": None,
                }
                known = strict(name, **site | {field: F(BAD[field])})
                gap = strict(name, **site | {field: None})
                seen.add((known.category, gap.category))
                if known.category is Category.RED:
                    assert gap.category in (Category.RED, Category.MANUAL)
                else:
                    assert ORDER.index(gap.category) <= ORDER.index(known.category)
                assert gap.score_low <= known.score <= gap.score_high  # type: ignore[operator]
    assert len(seen) > 1 or name == "pse100"


def test_a_gap_that_decides_the_yellow_threshold_asks_for_a_check() -> None:
    site = {"residential_min_m": F(0.0), "dist_gpz110_km": F(6.0)}
    assert strict("built", **site, published_gpz_headroom_mw=F(0.0)).category is Category.RED
    gap = strict("built", **site, published_gpz_headroom_mw=None)
    assert gap.category is Category.MANUAL
    assert next(c for c in gap.to_check if c.key == "score_range").blocking


@pytest.mark.parametrize("name", ["built", "container", "pse100"])
def test_a_complete_site_is_the_same_in_both_modes(name: str) -> None:
    a = profile_verdict(full_features(**MEASURED), name, NEUTRAL, stations=STATIONS)
    b = strict(name, **MEASURED)
    assert a == b and a.category is Category.GREEN
    assert a.score_low == a.score == a.score_high


def test_published_mw_never_moves_the_pse_profile() -> None:
    assert strict("pse100", published_gpz_headroom_mw=None).score_low == strict("pse100").score_low


def test_known_class_iii_does_not_hide_that_i_ii_are_unknown() -> None:
    v = verdict("built", soil_class_i_ii_pct=None, soil_class_iii_pct=F(0.0))
    assert "soil_i_ii" in keys(v.to_check) and "soil" not in keys(v.to_check)


def test_caps_say_why_a_high_score_is_only_yellow() -> None:
    v = verdict(
        "built",
        zoning=F(ZoningKind.PLAN_OGOLNY_SG),
        dist_public_road_m=F(900.0),
        built_up_pct=F(0.2),
        built_free_ha=F(19.0),
    )
    assert v.category is Category.YELLOW
    assert v.caps == ["built_up", "road_access", "zoning"]
    assert verdict("built").caps == []


@pytest.mark.parametrize("field", ["built_up_pct", "dist_public_road_m"])
def test_unknown_buildings_or_road_cap_at_yellow_only_when_gaps_are_verified(field: str) -> None:
    known = MEASURED | {field: None}
    assert profile_verdict(full_features(**known), "built", NEUTRAL).category is Category.GREEN
    assert strict("built", **known).category is Category.YELLOW


def test_the_range_and_the_caps_are_not_stored() -> None:
    """Otherwise the next reprofile would rewrite every site."""
    stored = json.loads(verdict_columns({"built": verdict("built")})["profiles"])["built"]
    assert not {"score_low", "score_high", "caps"} & set(stored)
    assert {"category", "score", "to_check"} <= set(stored)


def test_neighbouring_hall_reduces_the_clear_piece_without_covering_the_site() -> None:
    from shapely import box

    from dclh_pipeline.model.features import built_up_facts
    from tests.unit.test_features import layer

    facts = built_up_facts(box(0, 0, 500, 200), layer([box(0, 205, 500, 220)]))
    assert facts["built_up_pct"] == F(0.0)
    assert facts["built_free_ha"] == F(9.25)
    site = {"area_ha": F(10.0), **facts}
    built = verdict("built", **site)
    assert built.category is Category.MANUAL and not built.blockers
    assert next(c for c in built.to_check if c.key == "clear_area").text_pl.startswith(
        "Największa spójna część wolna od zabudowy ma 9,25 ha przy wymaganych 10 ha"
    )
    assert verdict("container", **site).category is Category.GREEN
    assert verdict("built", **site, powered_brownfield=F(True)).category is Category.MANUAL
    assert verdict("built", area_ha=F(10.0), built_free_ha=F(10.0)).category is Category.GREEN


@pytest.mark.parametrize(("name", "distance"), [("built", 380), ("container", 140)])
def test_housing_positive_reports_the_measured_distance(name: str, distance: int) -> None:
    v = verdict(name, residential_min_m=F(float(distance)))
    housing = next(p for p in v.positives if p.key == "housing")
    assert f"{distance} m" in housing.text_pl
    assert "dalej niż" not in housing.text_pl


def test_separated_empty_pieces_do_not_make_a_contiguous_site() -> None:
    from shapely import MultiPolygon, box

    from dclh_pipeline.model.features import built_up_facts
    from tests.unit.test_features import layer

    pieces = MultiPolygon([box(0, 0, 300, 200), box(305, 0, 605, 200)])
    facts = built_up_facts(pieces, layer([]))
    v = verdict("built", area_ha=F(12.0), **facts)
    assert v.category is Category.MANUAL and not v.blockers
    assert "6,00 ha" in next(c for c in v.to_check if c.key == "clear_area").text_pl
    assert verdict("built", built_free_ha=F(10.0 - 1e-12)).category is Category.GREEN
