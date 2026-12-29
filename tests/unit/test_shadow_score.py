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
    zero = result(replace(BASE, published_gpz_headroom_mw=F(0)))
    assert missing["profile_score"] == zero["profile_score"]
    assert missing["color"] == "manual"
    assert rank([missing, zero, result()])[0] == result()
    assert result(replace(BASE, dist_gpz110_operator_km=None))["profile_score"] < result()["profile_score"]
