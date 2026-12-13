"""connection_costs: the arithmetic, the refusals, and that it equals the web calculator's constants."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
from mcp.server.fastmcp.exceptions import ToolError

from dclh_api.mcp import tools_costs
from dclh_pipeline.config import load_scoring
from tests.unit.test_mcp_tools import anyio_backend, call, mcp  # noqa: F401

pytestmark = pytest.mark.anyio
WEB = Path(__file__).parents[2] / "web" / "src" / "lib" / "connectionCost.ts"


async def test_60_mw_is_5_4_mln_frozen(mcp: Any) -> None:  # noqa: F811
    out = await call(mcp, "connection_costs", mw=60)
    assert out["application_fee"]["pln"] == 60_000
    assert out["advance"]["pln"] == 3_600_000
    assert out["security"]["pln"] == 1_800_000
    assert out["frozen_pln"] == 5_400_000
    assert not any(out[k]["cap_applied"] for k in ("application_fee", "advance", "security"))


async def test_caps_apply_from_100_mw_and_security_stops_at_100(mcp: Any) -> None:  # noqa: F811
    at_100 = await call(mcp, "connection_costs", mw=100)
    assert at_100["application_fee"]["pln"] == 100_000
    assert at_100["advance"]["pln"] == 6_000_000
    assert not at_100["application_fee"]["cap_applied"]  # exactly at the cap
    big = await call(mcp, "connection_costs", mw=250)
    assert big["application_fee"]["cap_applied"] and big["advance"]["cap_applied"]
    assert big["advance"]["pln"] == 6_000_000
    assert big["security"]["pln"] == 3_000_000 and big["security"]["cap_applied"]
    assert "open_question" in big and "open_question" not in at_100


@pytest.mark.parametrize("mw", [0, -5, 1000.5, float("nan")])
async def test_invalid_power_is_refused_in_polish(mcp: Any, mw: float) -> None:  # noqa: F811
    with pytest.raises(ToolError, match="Moc musi być"):
        await call(mcp, "connection_costs", mw=mw)


async def test_needs_mw_or_site(mcp: Any) -> None:  # noqa: F811
    with pytest.raises(ToolError, match="Podaj moc"):
        await call(mcp, "connection_costs")


async def test_metadata_and_caveats(mcp: Any) -> None:  # noqa: F811
    out = await call(mcp, "connection_costs", mw=80)
    for key in ("application_fee", "advance", "security", "validity"):
        assert out[key]["confidence"] == "estimated" and out[key]["source_id"] and out[key]["as_of"]
    assert out["validity"]["conditions_valid_months"] == 12
    text = " ".join(out["caveats"])
    assert "weryfikacji prawnej" in text and "SPV" in text and "porada prawna" in text


def test_python_rules_equal_the_web_constants() -> None:
    src = WEB.read_text(encoding="utf-8")
    block = src.split("DEFAULT_CONNECTION_RULES")[1].split("};")[0]
    web = {k: float(v.replace("_", "")) for k, v in re.findall(r"(\w+):\s*([\d_]+)", block)}
    cc = load_scoring().connection_cost
    assert web == {
        "feePlnPerKw": cc.application_fee_pln_per_kw,
        "feeCapPln": cc.application_fee_max_pln,
        "advancePlnPerKw": cc.advance_pln_per_kw,
        "advanceCapPln": cc.advance_max_pln,
        "securityPlnPerKw": cc.security_pln_per_kw,
        "securityMaxMw": cc.security_applies_up_to_mw,
        "linePlnPerKm": cc.line_pln_per_km,
        "cablePlnPerKm": cc.cable_pln_per_km,
    }


def test_python_timing_equals_the_web_timing() -> None:
    src = WEB.read_text(encoding="utf-8")
    block = src.split("export const DEFAULT_CONNECTION_TIMING")[1].split("};")[0]
    web = {k: int(v) for k, v in re.findall(r"(\w+):\s*(\d+)", block)}
    t = load_scoring().connection_timing
    assert web == {
        "conditionsDays": t.conditions_days,
        "buildMonthsMin": t.build_months_min,
        "buildMonthsMax": t.build_months_max,
        "designPermitsMonths": t.design_permits_months,
        "mpzpChangeMonthsMax": t.mpzp_change_months_max,
        "transformerLeadMonths": t.transformer_lead_months,
        "cableLeadMonths": t.cable_lead_months,
        "switchgearLeadMonths": t.switchgear_lead_months,
    }
    assert (t.conditions_days, t.build_months_min, t.build_months_max) == (150, 6, 12)
    assert (t.design_permits_months, t.mpzp_change_months_max) == (12, 36)
    assert (t.transformer_lead_months, t.cable_lead_months, t.switchgear_lead_months) == (24, 18, 18)


async def test_timing_is_in_every_answer(mcp: Any) -> None:  # noqa: F811
    out = (await call(mcp, "connection_costs", mw=60))["timing"]
    assert (out["conditions_days"], out["build_months_min"], out["build_months_max"]) == (150, 6, 12)
    assert out["label"] == "orientacyjnie, wymaga weryfikacji"
    assert (out["design_permits_months"], out["mpzp_change_months_max"]) == (12, 36)
    assert (out["transformer_lead_months"], out["cable_lead_months"], out["switchgear_lead_months"]) == (
        24,
        18,
        18,
    )
    assert "transformator" in out["note"] and "nie jest termin" in out["note"] and "PSE" in out["note"]
    assert out["confidence"] == "estimated" and out["source_id"] and out["as_of"] == "2026-12-07"


def test_line_targets_equal_the_web_targets() -> None:
    src = WEB.read_text(encoding="utf-8")
    block = src.split("export const LINE_TARGETS")[1].split("}")[0]
    assert re.findall(r"(\w+):", block) == list(tools_costs.LINE_TARGETS)


def _fact(km: float) -> dict[str, Any]:
    return {
        "value": km,
        "source_id": "osm_power",
        "as_of": "2026-10-10T06:00:00+00:00",
        "confidence": "estimated",
    }


def test_line_build_takes_the_nearer_target_times_the_rate() -> None:
    cc = load_scoring().connection_cost
    assert cc.line_pln_per_km == 4_000_000 and cc.cable_pln_per_km == 6_700_000
    out = tools_costs.line_build(cc, {"dist_line110_km": _fact(2.5), "dist_gpz110_operator_km": _fact(4.0)})
    assert out["km"] == 2.5 and out["pln"] == 10_000_000 and out["target"] == "najbliższa linia 110 kV"
    assert out["pln_cable"] == 16_750_000 and out["cable_rate_pln_per_km"] == 6_700_000
    assert "decyzji środowiskowej" in out["cable_note"] and "4×" in out["cable_note"]
    assert out["confidence"] == "estimated" and out["source_id"] and out["as_of"]
    assert out["distance"] == {
        "source_id": "osm_power",
        "as_of": "2026-10-10T06:00:00+00:00",
        "confidence": "estimated",
    }
    assert "linii prostej" in out["note"] and "1,5–2 roku" in out["note"]
    gpz = tools_costs.line_build(cc, {"dist_line110_km": _fact(9), "dist_gpz110_operator_km": _fact(1.2)})
    assert gpz["target"] == "najbliższy GPZ operatora" and gpz["pln"] == 4_800_000
    assert gpz["pln_cable"] == 8_040_000


def test_line_build_at_zero_km_costs_nothing() -> None:
    out = tools_costs.line_build(load_scoring().connection_cost, {"dist_line110_km": _fact(0)})
    assert out["km"] == 0 and out["pln"] == 0 and out["pln_cable"] == 0 and out["confidence"] == "estimated"


@pytest.mark.parametrize(
    "features",
    [
        {},
        {"dist_line110_km": None},
        {"dist_gpz110_km": _fact(1)},
        {"dist_line110_km": {**_fact(1), "value": "x"}},
    ],
)
def test_line_build_without_a_distance_is_missing(features: dict[str, Any]) -> None:
    out = tools_costs.line_build(load_scoring().connection_cost, features)
    assert (
        out["km"] is None
        and out["pln"] is None
        and out["pln_cable"] is None
        and out["confidence"] == "missing"
    )
    assert out["rate_pln_per_km"] == 4_000_000 and out["note"]


async def test_mw_alone_has_no_line_block(mcp: Any) -> None:  # noqa: F811
    assert "line_build" not in await call(mcp, "connection_costs", mw=60)


def test_compute_matches_the_web_formula() -> None:
    cc = load_scoring().connection_cost
    for mw in (0.5, 60, 99.9, 150, 400):
        kw = mw * 1000
        out = tools_costs.compute(cc, mw)
        assert out["application_fee"]["pln"] == min(kw * 1, 100_000)
        assert out["advance"]["pln"] == min(kw * 60, 6_000_000)
        assert out["security"]["pln"] == min(kw, 100_000) * 30
