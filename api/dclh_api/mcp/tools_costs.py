"""What securing a grid connection ties up, for Claude. The figures are the site card's (`scoring.yaml`)."""

from __future__ import annotations

import math
from typing import Annotated, Any

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field
from sqlalchemy import text

from dclh_api.mcp.context import run_db
from dclh_pipeline.config import ConnectionCost, ConnectionTiming, load_scoring

READ_ONLY = ToolAnnotations(
    readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False
)

MAX_MW = 1000
# The rules came into force with the amendment; this is the date every figure is "as of".
AS_OF = "2026-04-30"
SOURCE_ID = "prawo_energetyczne_nowelizacja_2026"

CAVEATS = [
    "Kwoty wymagają weryfikacji prawnej: to interpretacja nowelizacji Prawa energetycznego (od 30.04.2026), "
    "a stawki można zmienić w konfiguracji aplikacji. To nie jest porada prawna.",
    "Przeniesienie warunków przyłączenia na kupującego jest prawnie sporne (wyrok sądu apelacyjnego "
    "z 2013 r. uznał je za prawa publicznoprawne, których nie można przenieść). Zwykle stosuje się obejście: "
    "projekt w spółce celowej (SPV) i sprzedaż jej udziałów.",
    "Zaliczka i zabezpieczenie to pieniądze zamrożone na czas projektu; opłata za wniosek jest wydana.",
]


# Expert figures from the grid expert call (docs/PLAN.md, backlog B3); the rate itself is in scoring.yaml.
LINE_SOURCE_ID = "grid_expert_call_2026_12_04"
LINE_AS_OF = "2026-12-04"
# Feature keys the line estimate measures from (first wins a tie), with their labels.
LINE_TARGETS = {
    "dist_line110_km": "najbliższa linia 110 kV",
    "dist_gpz110_operator_km": "najbliższy GPZ operatora",
}
LINE_NOTE = (
    "Orientacyjnie: odległość w linii prostej × stawka za km. Rzeczywista trasa jest dłuższa "
    "(omija zabudowę, lasy, wody), więc koszt jest zaniżony. Wg eksperta: 20 km linii 110 kV dwutorowej "
    "ok. 80 mln zł, z drugim GPZ ok. 100 mln zł; transformator 400/110 kV 380 MVA kosztował 24 mln zł, "
    "czas dostawy 1,5–2 roku."
)
# Grid expert meeting of 07.12.2026 (docs/PLAN.md, backlog C1): cable rate and connection timing.
EXPERT_MEETING_SOURCE_ID = "grid_expert_meeting_2026_12_07"
EXPERT_MEETING_AS_OF = "2026-12-07"
CABLE_NOTE = (
    "Kabel jest formalnie łatwiejszy niż linia napowietrzna: to inwestycja celu publicznego bez decyzji "
    "środowiskowej (słupy jej wymagają). Górna granica to kabel aluminiowy 800 mm²; miedziany ok. 4× droższy."
)
TIMING_NOTE = (
    "Projekt i pozwolenia idą równolegle z zamówieniem sprzętu; ścieżką krytyczną jest zwykle transformator. "
    "Zmiana MPZP dodaje do 3 lat. Terminy są takie same dla sieci 110 kV (OSD) i 220/400 kV (PSE); "
    "dłuższa trasa dodaje kilka miesięcy. To nie jest termin przyłączenia."
)
TIMING_LABEL = "orientacyjnie, wymaga weryfikacji"


def timing(rules: ConnectionTiming) -> dict[str, Any]:
    """Indicative timing: conditions in days, build in months. Same as the card's "Harmonogram" block."""
    return {
        "conditions_days": rules.conditions_days,
        "build_months_min": rules.build_months_min,
        "build_months_max": rules.build_months_max,
        "design_permits_months": rules.design_permits_months,
        "mpzp_change_months_max": rules.mpzp_change_months_max,
        "transformer_lead_months": rules.transformer_lead_months,
        "cable_lead_months": rules.cable_lead_months,
        "switchgear_lead_months": rules.switchgear_lead_months,
        "label": TIMING_LABEL,
        "note": TIMING_NOTE,
        "source_id": EXPERT_MEETING_SOURCE_ID,
        "as_of": EXPERT_MEETING_AS_OF,
        "confidence": "estimated",
    }


def line_build(rules: ConnectionCost, features: dict[str, Any]) -> dict[str, Any]:
    """Indicative cost of building a 110 kV connection to the nearer of the 110 kV line and the operator GPZ,
    as a range from overhead line (`pln`) to aluminium cable (`pln_cable`).
    `features` is a site's `detail.features` ({key: {value, source_id, as_of, confidence}}).
    Same arithmetic as `lineBuild` in web/src/lib/connectionCost.ts (a test keeps them equal)."""
    best: tuple[float, str] | None = None
    for key in LINE_TARGETS:
        fact = features.get(key)
        value = fact.get("value") if isinstance(fact, dict) else None
        if not isinstance(value, int | float) or isinstance(value, bool) or not math.isfinite(value):
            continue
        if value >= 0 and (best is None or value < best[0]):
            best = (float(value), key)
    base = {
        "rate_pln_per_km": rules.line_pln_per_km,
        "cable_rate_pln_per_km": rules.cable_pln_per_km,
        "note": LINE_NOTE,
        "cable_note": CABLE_NOTE,
        "source_id": LINE_SOURCE_ID,
        "as_of": LINE_AS_OF,
    }
    if best is None:
        return {**base, "km": None, "target": None, "pln": None, "pln_cable": None, "confidence": "missing"}
    km, key = best
    fact = features[key]
    return {
        **base,
        "km": km,
        "target": LINE_TARGETS[key],
        "pln": _pln(km * rules.line_pln_per_km),
        "pln_cable": _pln(km * rules.cable_pln_per_km),
        "confidence": "estimated",
        "distance": {k: fact.get(k) for k in ("source_id", "as_of", "confidence")},
    }


def _pln(value: float) -> float:
    return round(value, 2)


def compute(rules: ConnectionCost, mw: float) -> dict[str, Any]:
    """Same arithmetic as `connectionCost` in web/src/lib/connectionCost.ts (a test keeps them equal)."""
    kw = mw * 1000
    fee_raw = kw * rules.application_fee_pln_per_kw
    advance_raw = kw * rules.advance_pln_per_kw
    security_kw = min(kw, rules.security_applies_up_to_mw * 1000)
    fee = min(fee_raw, rules.application_fee_max_pln)
    advance = min(advance_raw, rules.advance_max_pln)
    security = security_kw * rules.security_pln_per_kw
    confidence = "verified" if rules.verified else "estimated"
    meta = {"source_id": SOURCE_ID, "as_of": AS_OF, "confidence": confidence}
    return {
        "mw": mw,
        "currency": "PLN",
        "application_fee": {
            "pln": _pln(fee),
            "rate_pln_per_kw": rules.application_fee_pln_per_kw,
            "cap_pln": rules.application_fee_max_pln,
            "cap_applied": fee_raw > rules.application_fee_max_pln,
            **meta,
        },
        "advance": {
            "pln": _pln(advance),
            "rate_pln_per_kw": rules.advance_pln_per_kw,
            "cap_pln": rules.advance_max_pln,
            "cap_applied": advance_raw > rules.advance_max_pln,
            **meta,
        },
        "security": {
            "pln": _pln(security),
            "rate_pln_per_kw": rules.security_pln_per_kw,
            "charged_up_to_mw": rules.security_applies_up_to_mw,
            "cap_applied": mw > rules.security_applies_up_to_mw,
            **meta,
        },
        "frozen_pln": _pln(advance + security),
        "total_pln": _pln(fee + advance + security),
        "frozen_note": "frozen = zaliczka + zabezpieczenie (zamrożone); total = frozen + opłata (wydana).",
        "validity": {
            "conditions_valid_months": rules.conditions_valid_months,
            "milestones": "Umowa wygasa, gdy nie dotrzymasz kamieni milowych pozwolenia na budowę.",
            "re_verification": "Operator weryfikuje warunki ponownie przed podpisaniem umowy.",
            **meta,
        },
        "legal_basis": rules.legal_basis,
        "verified": rules.verified,
        "caveats": CAVEATS,
        **(
            {
                "open_question": f"Zabezpieczenie „do {rules.security_applies_up_to_mw:g} MW”; brief nie "
                "określa powyżej tej mocy. Liczymy jak karta lokalizacji (zabezpieczenie bez zmian). "
                "Do wyjaśnienia prawnego."
            }
            if mw > rules.security_applies_up_to_mw
            else {}
        ),
    }


def register(mcp: FastMCP) -> None:
    @mcp.tool(annotations=READ_ONLY)
    async def connection_costs(
        mw: Annotated[
            float | None, Field(description=f"Requested connection power in MW (above 0, up to {MAX_MW})")
        ] = None,
        site_id: Annotated[
            str | None, Field(description="Site id: with no `mw`, its estimated_mw (land capacity) is used")
        ] = None,
    ) -> dict[str, Any]:
        """What securing a grid connection of `mw` MW ties up: application fee, advance and security, with the
        caps, how long conditions stay valid and the legal caveats, plus indicative `timing` (conditions in
        days, build in months). With a `site_id` also `line_build`: overhead line (`pln`) to aluminium
        cable (`pln_cable`) over the straight-line distance. Same figures as the site card.
        These are legal interpretations that need verification, not legal advice."""
        if mw is None and site_id is None:
            raise ToolError("Podaj moc w MW (mw) albo identyfikator lokalizacji (site_id).")
        features: dict[str, Any] | None = None
        mw_from_site = False
        if site_id is not None:

            def lookup(session: Any, _user: Any) -> tuple[float, dict[str, Any]] | None:
                row = session.execute(
                    text("SELECT estimated_mw, detail -> 'features' FROM sites WHERE site_id = :id"),
                    {"id": site_id},
                ).first()
                return None if row is None else (float(row[0]), row[1] or {})

            found = await run_db(lookup)
            if found is None:
                raise ToolError(f"Nie znaleziono lokalizacji {site_id}.")
            features = found[1]
            if mw is None:
                mw, mw_from_site = found[0], True
        assert mw is not None  # given, or taken from the site above
        if not math.isfinite(mw) or mw <= 0 or mw > MAX_MW:
            raise ToolError(f"Moc musi być większa od 0 i nie większa niż {MAX_MW} MW (podano {mw}).")
        scoring = load_scoring()
        rules = scoring.connection_cost
        out = compute(rules, mw)
        out["timing"] = timing(scoring.connection_timing)
        if site_id is not None and features is not None:
            out["site_id"] = site_id
            out["line_build"] = line_build(rules, features)
        if mw_from_site:
            out["mw_source"] = "estimated_mw lokalizacji (pojemność gruntu, nie moc z sieci)"
        return out
