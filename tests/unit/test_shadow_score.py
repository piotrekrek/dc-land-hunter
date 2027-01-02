from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

from shapely import box

from dclh_pipeline.config import load_profiles
from dclh_pipeline.model.features import GeomIndex, Layer
from dclh_pipeline.scoring.engine import score_site
from dclh_pipeline.scoring.rating import RatingRules, small_site_config, to_jsonable
from scripts.shadow_score import COMMERCIAL, LAYERS, assess, rank
from tests.unit.test_scoring import CFG, F, full_features

TODAY = date(2026, 12, 29)
RULES = RatingRules(CFG, small_site_config(CFG), load_profiles())
LAND = box(300000, 400000, 300500, 400300)
STRIP = box(300000, 400000, 300100, 400300)
BASE = full_features(
    area_ha=F(15),
    dist_public_road_m=F(10),
    dist_gpz110_operator_km=F(1),
    published_gpz_headroom_mw=replace(F(60), as_of=datetime(2026, 12, 1, tzinfo=UTC)),
)
ZERO = replace(BASE.published_gpz_headroom_mw, value=0)  # a fresh publication of no capacity
REVIEW = dict(profile="built", scope_verified=True, source_id="test", as_of=str(TODAY))


def result(f=BASE, layers=None, review=None, name="built", **changes):
    row = dict(
        geom=LAND.wkb,
        site_id="test",
        kind="standard",
        features=to_jsonable(f),
        stored={},
        node_km=1,
        node2_km=2,
        level="conditions_issued",
        document_date=TODAY,
        conditions_expiry=TODAY,
        attached=True,
        built_up_confirmed=False,
        rejected=False,
        excluded=False,
        sampled=None,
        grid60=None,
        score=60,
        estimated_mw=90,
        priority=False,
        verdict_built="green",
        verdict_pse100="yellow",
        verdict_container="green",
    )
    return assess(row | changes, RULES, name, TODAY, layers or {}, review or {})


def test_union_and_protected_land():
    layers = {
        k: Layer("test", GeomIndex([STRIP] if k in ("forest", "flood_10_or_1") else [])) for k in LAYERS
    }
    f = replace(BASE, forest_pct=F(20), flood_10_or_1_pct=F(20))
    assert score_site(f, CFG).excluded
    r = result(f, layers, excluded=True, stored={"exclusions": [dict(mode="exclude", key="forest_pct_over")]})
    assert r["net_ha"] == r["largest_ha"] == 12 and r["color"] == "yellow"
    assert result(f)["color"] == "manual"
    layers["forest"] = Layer("test", GeomIndex([box(300200, 400000, 300300, 400300)]))
    assert result(f, layers)["color"] == "red"
    layers["flood_10_or_1"] = layers["forest"]
    assert result(f, layers)["largest_ha"] == 6 and result(f, layers)["color"] == "manual"
    layers["protected_nature"] = layers["forest"]
    assert result(replace(f, protected_nature_pct=F(20)), layers)["color"] == "red"
    assert result(replace(BASE, forest_pct=None))["net_ha"] is None


def test_power_and_holds():
    assert result()["power"] == "E3" and result()["color"] == "yellow"
    good = result(review=REVIEW | dict.fromkeys(COMMERCIAL, 80))
    assert good["power"] == "E5" and good["color"] == "green" and good["investment"] == 80
    assert result(review=REVIEW, conditions_expiry=TODAY - timedelta(days=1))["power"] == "E3"
    assert result(review=REVIEW, attached=False)["power"] == "E3"
    assert result(review=REVIEW, built_up_confirmed=True)["color"] == "red"
    assert result(review=REVIEW, rejected=True)["color"] == "red"
    assert result(name="pse100")["color"] == "red"
    small = result(kind="small", name="container", estimated_mw=4, grid60="possible")
    assert not small["listed"] and small["investment"] is None


def test_missing_does_not_beat_positive_data():
    missing = result(replace(BASE, published_gpz_headroom_mw=None))
    zero = result(replace(BASE, published_gpz_headroom_mw=ZERO))
    assert missing["profile_score"] == zero["profile_score"]
    assert missing["color"] == zero["color"] == "yellow" and missing["unknown"] == ["headroom"]
    assert missing["technical"] < zero["technical"] and missing["confidence"] < zero["confidence"]
    assert rank([missing, zero, result()])[0] == result()
    assert result(replace(BASE, dist_gpz110_operator_km=None))["profile_score"] < result()["profile_score"]


def test_grid_examples_and_stale_evidence():
    weak = replace(
        BASE,
        dist_gpz110_km=F(2),
        dist_gpz110_operator_km=F(2),
        published_gpz_headroom_mw=replace(BASE.published_gpz_headroom_mw, value=0),
    )
    strong = replace(BASE, dist_gpz110_km=F(4), dist_gpz110_operator_km=F(4))
    a = result(weak, score=64.57, site_id="a")
    b = result(strong, score=57.82, site_id="b")
    assert rank([a, b])[0] == b
    assert result(weak, review=REVIEW)["color"] == "manual"
    stale = replace(
        BASE,
        published_gpz_headroom_mw=replace(
            BASE.published_gpz_headroom_mw, as_of=datetime(2024, 1, 1, tzinfo=UTC)
        ),
    )
    assert result(stale)["power"] == "E2"
    assert result(stale)["color"] == "yellow" and result(stale)["unknown"] == ["headroom_stale"]
    # A zero too old to count is no conflict with issued conditions either.
    old_zero = replace(BASE, published_gpz_headroom_mw=replace(ZERO, as_of=datetime(2024, 1, 1, tzinfo=UTC)))
    assert result(old_zero, review=REVIEW)["color"] == "green"
    assert result(review={"source_id": "test", "profile": "built"})["power"] == "E3"
    assert result(review=REVIEW | {"as_of": "2022-01-01"})["power"] == "E3"
    assert result(review=REVIEW | {"analysis_verified": True}, attached=False)["power"] == "E4"
    assert (
        result(
            stored={
                "exclusions": [dict(mode="exclude", key="outside_aoi", penalty_points=0, reason_pl="test")]
            }
        )["color"]
        == "red"
    )


def test_gaps_without_a_source_never_decide_the_colour():
    bare = replace(BASE, on_heritage_register=None, published_gpz_headroom_mw=None)
    good = result(bare, review=REVIEW)
    assert good["color"] == "green" and good["critical"] == []
    assert good["unknown"] == ["headroom", "on_heritage_register"]
    assert result(bare)["color"] == result(bare, name="container")["color"] == "yellow"
    # Without points for the missing capacity the soft score is under the yellow cut-off; the colour is not.
    weak = replace(bare, dist_gpz110_km=F(9), dist_gpz110_operator_km=F(9), residential_min_m=F(330))
    assert result(weak)["profile_score"] < 45 and result(weak)["color"] == "yellow"
    assert result(replace(weak, published_gpz_headroom_mw=ZERO))["color"] == "red"
    # Gaps a source can close still hold the site back.
    assert result(replace(bare, built_up_pct=None), review=REVIEW)["color"] == "yellow"


def test_station_operator_not_measured_yet():
    old = replace(BASE, dist_gpz110_operator_km=None, dist_gpz110_unknown_km=None)
    r = result(old)
    assert r["color"] == "yellow" and "operator" in r["unknown"] and "operator" not in r["critical"]
    assert rank([r, result()])[0] == result()  # the gap still costs points
    # Half points for an unmeasured operator would drop this site under the yellow cut-off; the colour ignores them.
    weak = replace(old, published_gpz_headroom_mw=None, dist_gpz110_km=F(6), residential_min_m=F(300))
    assert result(weak)["profile_score"] < 45 and result(weak)["color"] == "yellow"
    far = replace(weak, dist_gpz110_km=F(15), residential_min_m=F(250))
    assert result(far)["color"] == "red"  # weak land stays rejected instead of moving to manual


def test_small_and_pse_profiles():
    land = box(300000, 400000, 300100, 400100)
    small = result(
        replace(BASE, area_ha=F(1)),
        geom=land.wkb,
        kind="small",
        name="container",
        estimated_mw=6,
        grid60="strong",
    )
    assert not small["listed"] and small["color"] == "yellow"
    campus = replace(BASE, area_ha=F(20), published_gpz_headroom_mw=None, dist_gpz110_operator_km=None)
    land = box(300000, 400000, 300500, 400400)
    assert result(campus, geom=land.wkb, name="pse100")["color"] == "yellow"
    # One station within 10 km is enough for yellow (owner, 2.01.2027); past that the second one is required.
    assert result(campus, geom=land.wkb, name="pse100", node2_km=None)["color"] == "yellow"
    assert result(campus, geom=land.wkb, name="pse100", node_km=15, node2_km=None)["color"] == "red"
