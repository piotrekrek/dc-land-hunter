"""F1: with `search.sampling: deferred` a search stops at level 1, and "not checked yet" is never "bad"."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from dclh_pipeline.config import load_profiles, load_scoring
from dclh_pipeline.model.features import SiteLayers
from dclh_pipeline.model.provenance import Confidence
from dclh_pipeline.powiat_search import point_samplers
from dclh_pipeline.profiles import Category, profile_verdict
from dclh_pipeline.scoring.engine import score_site
from dclh_pipeline.scoring.types import Fact, SiteFeatures, ZoningKind
from dclh_pipeline.search import run_search
from tests.unit.test_search import AREA, CFG, grid, parcels

AS_OF = datetime(2026, 12, 21, tzinfo=UTC)


def cfg_with(sampling: str):  # type: ignore[no-untyped-def]
    cfg = load_scoring()
    return cfg.model_copy(update={"search": cfg.search.model_copy(update={"sampling": sampling})})


def test_deferred_search_has_no_point_samplers_and_inline_has_both() -> None:
    stub = SimpleNamespace()
    deferred = point_samplers(cfg_with("deferred"), stub, stub, stub, lambda: None)  # type: ignore[arg-type]
    assert deferred.zoning is None and deferred.soil is None
    inline = point_samplers(cfg_with("inline"), stub, stub, stub, lambda: None)  # type: ignore[arg-type]
    assert inline.zoning is not None and inline.soil is not None


def test_the_default_stays_inline_until_the_switch() -> None:
    assert load_scoring().search.sampling == "inline"


def test_a_search_without_samplers_leaves_sites_at_level_1_with_no_soil_fact() -> None:
    result = run_search(AREA, SiteLayers(grid=grid()), CFG, lambda tiles: parcels())
    kept = [s for s in result.scored if not s.score.excluded]
    assert kept and all(s.depth == 1 for s in kept)
    assert all(s.features.soil_class_iii_pct is None for s in kept)
    assert result.report.kiug_answers == {} and result.report.kimpzp_answers == {}


def sampled(pct: float) -> Fact[float]:
    return Fact(pct, "kiug", AS_OF, Confidence.ESTIMATED)


def good_site(**over: object) -> SiteFeatures:
    base = {
        "area_ha": Fact(30.0, "egib", AS_OF, Confidence.VERIFIED),
        "zoning": Fact(ZoningKind.MPZP_PRODUCTION, "kimpzp", AS_OF, Confidence.ESTIMATED),
        "dist_gpz110_km": Fact(0.5, "osm_power", AS_OF, Confidence.ESTIMATED),
        "residential_min_m": Fact(900.0, "bdot10k", AS_OF, Confidence.VERIFIED),
    }
    return SiteFeatures(**{**base, **over})  # type: ignore[arg-type]


def test_missing_soil_costs_no_points_and_says_it_was_not_checked_yet() -> None:
    cfg = load_scoring()
    with_soil = score_site(good_site(soil_class_iii_pct=sampled(5.0)), cfg)
    without = score_site(good_site(), cfg)
    assert without.score == with_soil.score  # a clean sample (<30%) and "not checked" both cost nothing
    item = next(i for i in without.items if i.key == "pen_soil_iii")
    assert item.points == 0 and item.confidence is Confidence.MISSING
    assert "nie sprawdzono jeszcze" in item.explanation_pl


@pytest.mark.parametrize("profile", ["built", "container"])
def test_missing_soil_alone_never_turns_a_verdict_to_manual(profile: str) -> None:
    profiles = load_profiles()
    checked = profile_verdict(good_site(soil_class_iii_pct=sampled(5.0)), profile, profiles)
    unchecked = profile_verdict(good_site(), profile, profiles)
    assert unchecked.category is not Category.MANUAL
    assert unchecked.category is checked.category or checked.category is Category.GREEN
    soil = [c for c in unchecked.to_check if c.key == "soil"]
    assert soil and not soil[0].blocking and "nie sprawdzono jeszcze" in soil[0].text_pl
