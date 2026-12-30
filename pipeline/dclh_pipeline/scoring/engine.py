"""Site scoring (brief section 6). A pure function of `SiteFeatures` and `ScoringConfig`.

Every category produces points on a 0..100 scale that is then multiplied by its weight, so the weights decide how
much each category matters and the whole score stays on 0..100. Within a category the sub-criteria have fixed
maxima that sum to 100 (grid sums to 118 and is capped, see docs/SCORING.md). The bonus category is expressed in
final-score points and capped at its weight. Penalties are subtracted afterwards.

Missing data scores 0, is shown as "?" and lowers `completeness`; `upside_score` is what the site would score if
every missing criterion turned out best-case.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, fields, replace
from datetime import datetime
from typing import Any

from dclh_pipeline.config import ScoringConfig, Target
from dclh_pipeline.model.gpz_text import published_gpz_text, without_station
from dclh_pipeline.model.provenance import Confidence
from dclh_pipeline.model.sites import EXPANSION_GAP_M
from dclh_pipeline.scoring.types import (
    PATH_MPZP_OR_ZPI,
    CategoryScore,
    Exclusion,
    Fact,
    GridBadge,
    ScoreItem,
    SiteFeatures,
    SiteScore,
    ZoningKind,
)

CATEGORIES = ("grid", "zoning", "land", "connectivity", "bonus")

# Fixed sub-criterion maxima (raw points inside a 0..100 category). Documented in docs/SCORING.md.
GRID_PROXIMITY_MAX = 60.0
GRID_N1_MAX = 10.0
GRID_NODE_MAX = 10.0
GRID_NODE_MAX_LARGE = 20.0
GRID_PLANNED_STATION_MAX = 5.0
GRID_ODB_MAX = 3.0
LAND_SIZE_MAX = 35.0
LAND_COMPACT_MAX = 25.0
LAND_PARCELS_MAX = 30.0
LAND_EXPANSION_MAX = 10.0
CONN_TELECOM_MAX = 50.0
CONN_CITY_MAX = 50.0
SOIL_III_PENALTY_THRESHOLD_PCT = 30.0
# A kept site with a home closer than this is penalised (TAK Partners checklist v1.6: 150-400 m is conditional,
# noise screens needed). Below `residential_within_m` the hard filter decides on the clear area. Was 300 m.
RESIDENTIAL_PENALTY_M = 400.0
# Criteria no source feeds yet (Baza OOŚ, KOWR, NID, soil classes I-II). Missing on every site, they say nothing
# about one: until a fact arrives they add no upside and do not lower the completeness.
NO_SOURCE_ITEMS = frozenset({"bonus_env", "bonus_seller"})


def ramp_down(value: float, full: float, zero: float) -> float:
    """1.0 at or below `full`, 0.0 at or above `zero`, linear in between (for distances: closer is better)."""
    if value <= full:
        return 1.0
    if value >= zero:
        return 0.0
    return (zero - value) / (zero - full)


# A forest is at least 0.10 ha (ustawa o lasach, art. 3); a smaller overlap is a seam between EGiB parcels and
# BDOT10k outlines. config/profiles.yaml (`hard.forest_min_ha`) holds the same number for the profiles.
FOREST_MIN_HA = 0.10


def net_area_ha(f: SiteFeatures, forest_min_ha: float = FOREST_MIN_HA) -> float | None:
    """The part of the site outside nature protection, flood zones Q10/Q1, forest and mining areas: what can be built.

    The shares are added, not unioned (forest often lies inside Natura 2000), so this errs low. A layer with no
    data counts as no overlap here; its gap is reported on its own. None when the site area is unknown.
    """
    if f.area_ha is None:
        return None
    area = f.area_ha.value
    shares = [
        x.value for x in (f.protected_nature_pct, f.flood_10_or_1_pct, f.mining_area_pct) if x is not None
    ]
    if f.forest_pct is not None and area * f.forest_pct.value / 100 >= forest_min_ha:
        shares.append(f.forest_pct.value)
    return max(0.0, area * (1.0 - min(100.0, sum(shares)) / 100.0))


def _plural(n: int, one: str, few: str, many: str) -> str:
    """Polish noun form for a count: 1 działka, 2-4 działki (but not 12-14), 5+ działek."""
    if n == 1:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many


def _n(x: float, digits: int = 1) -> str:
    """Polish decimal formatting for explanations."""
    return f"{x:.{digits}f}".replace(".", ",")


LINE_ROUTES_LABEL = "Trasy linii 110 kV w pobliżu"


def line_routes_text(n: int, radius_km: float) -> str:
    """What the 110 kV line count says: routes drawn on a map (OSM), never a confirmed second supply."""
    near = f"W promieniu {_n(radius_km, 0)} km"
    if n <= 0:
        return f"{near} nie wykryto linii 110 kV."
    text = f"{near} wykryto {n} {_plural(n, 'trasę', 'trasy', 'tras')} linii 110 kV."
    if n < 2:
        return text
    return f"{text} Niezależność zasilania wymaga potwierdzenia przez operatora."


def with_current_wording(
    items: list[dict[str, Any]], radius_km: float, published_gpz: dict[str, Any] | None = None
) -> list[dict[str, Any]]:
    """Stored score items with today's words for the 110 kV line count; points and values stay as stored.

    `published_gpz` is the stored `published_gpz` value: the published MW then says which station it is.

    Texts are stored with the score, so sites scored before 29.12.2026 still say "niezależne linie". A missing
    count keeps its text and gets only the label.
    """
    station = published_gpz_text(published_gpz)

    def reword(i: dict[str, Any]) -> dict[str, Any]:
        if i["key"] == "grid_n1":
            text = (
                {}
                if i.get("value") is None
                else {"explanation_pl": line_routes_text(int(i["value"]), radius_km)}
            )
            return i | {"label_pl": LINE_ROUTES_LABEL} | text
        if i["key"] == "grid_headroom" and station:
            return i | {"explanation_pl": f"{without_station(i['explanation_pl'])} {station}"}
        return i

    return [reword(i) for i in items]


@dataclass
class _Draft:
    """An item before category scaling."""

    key: str
    category: str
    label_pl: str
    raw: float
    max_raw: float
    upside_raw: float
    confidence: Confidence
    source_id: str | None
    as_of: datetime | None
    explanation_pl: str
    value: float | str | bool | None = None


def _missing(
    key: str, category: str, label: str, max_raw: float, what: str, *, upside: float | None = None
) -> _Draft:
    return _Draft(
        key,
        category,
        label,
        0.0,
        max_raw,
        max_raw if upside is None else upside,
        Confidence.MISSING,
        None,
        None,
        f"Brak danych: {what}. Liczone jako 0 pkt.",
    )


def _scored[T](
    key: str,
    category: str,
    label: str,
    fact: Fact[T] | None,
    max_raw: float,
    fn: Callable[[T], tuple[float, str]],
    what: str,
    *,
    missing_upside: float | None = None,
) -> _Draft:
    if fact is None:
        return _missing(key, category, label, max_raw, what, upside=missing_upside)
    raw, why = fn(fact.value)
    value = fact.value if isinstance(fact.value, (int, float, str, bool)) else str(fact.value)
    return _Draft(
        key, category, label, raw, max_raw, raw, fact.confidence, fact.source_id, fact.as_of, why, value
    )


# --------------------------------------------------------------------------- categories


def project_capacity(area_ha: float, target: Target) -> tuple[float, float, float]:
    """(land capacity MW, project MW, spare ha). The project is what the investor wants to build, capped by the land."""
    est_mw = area_ha * target.mw_per_ha
    return est_mw, min(est_mw, target.target_mw), max(0.0, area_ha - target.target_mw / target.mw_per_ha)


def _is_large_campus(target: Target) -> bool:
    """Only a larger project target needs 220/400 kV; spare land does not make the project bigger."""
    return target.target_mw > target.large_campus_mw


def _grid_items(f: SiteFeatures, cfg: ScoringConfig) -> list[_Draft]:
    g = cfg.grid
    large = _is_large_campus(cfg.target)
    items: list[_Draft] = []

    line, gpz = f.dist_line110_km, f.dist_gpz110_km
    if line is None and gpz is None:
        items.append(
            _missing(
                "grid_proximity",
                "grid",
                "Bliskość sieci 110 kV",
                GRID_PROXIMITY_MAX,
                "odległość do linii i GPZ 110 kV",
            )
        )
    else:
        line_s = ramp_down(line.value, g.line110_km_full, g.line110_km_zero) if line else 0.0
        # Only an operator's station is a connection point at full weight; a station of unknown class earns
        # `unknown_station_weight` of it; generator/customer stations earn nothing (see `other_station` below).
        op, unk = f.dist_gpz110_operator_km, f.dist_gpz110_unknown_km
        classed = op is not None or unk is not None
        if not classed:
            op = gpz  # features without station classes (stored before they existed): all count in full
        op_s = ramp_down(op.value, g.gpz110_km_full, g.gpz110_km_zero) if op else 0.0
        unk_s = (
            g.unknown_station_weight * ramp_down(unk.value, g.gpz110_km_full, g.gpz110_km_zero)
            if unk
            else 0.0
        )
        gpz_s = max(op_s, unk_s)
        gpz_used = op if op_s >= unk_s else unk
        best = max(line_s, gpz_s)
        used = line if line_s >= gpz_s and line else (gpz_used or gpz or line)
        assert used is not None
        parts = []
        if line:
            parts.append(
                f"linia 110 kV: {_n(line.value)} km (pełne punkty do {_n(g.line110_km_full)} km, zero od {_n(g.line110_km_zero)} km)"
            )
        ramp = f"pełne do {_n(g.gpz110_km_full)} km, zero od {_n(g.gpz110_km_zero)} km"
        if op:
            # Without a class nobody knows whose station it is, so the text must not call it the operator's.
            name = "GPZ operatora 110 kV" if classed else "stacja 110 kV/SN (właściciel nieustalony)"
            parts.append(f"{name}: {_n(op.value)} km ({ramp})")
        if unk:
            parts.append(
                f"stacja 110 kV/SN o nieustalonym właścicielu: {_n(unk.value)} km "
                f"({ramp}; punkty × {_n(g.unknown_station_weight, 2)}, bo nie wiadomo, czy to stacja OSD)"
            )
        items.append(
            _Draft(
                "grid_proximity",
                "grid",
                "Bliskość sieci 110 kV",
                best * GRID_PROXIMITY_MAX,
                GRID_PROXIMITY_MAX,
                best * GRID_PROXIMITY_MAX,
                used.confidence,
                used.source_id,
                used.as_of,
                "Liczy się lepszy z dwóch wskaźników: "
                + "; ".join(parts)
                + ". To przybliżenie, nie gwarancja mocy.",
                used.value,
            )
        )

    other = f.dist_other_station_km
    if other is not None and other.value <= g.other_station_context_km:
        kind = f.other_station_class.value if f.other_station_class else "customer"
        name = f.other_station_name.value if f.other_station_name else ""
        what = (
            "Stacja farmy wiatrowej, PV lub elektrowni"
            if kind == "generator"
            else "Stacja odbiorcza przemysłowa (nie OSD)"
        )
        hint = (
            "możliwy cable pooling lub PPA"
            if kind == "generator"
            else "możliwe wykorzystanie istniejącego przyłącza po uzgodnieniu z właścicielem"
        )
        items.append(
            _Draft(
                "grid_other_station",
                "grid",
                "Stacja 110 kV poza siecią OSD w pobliżu",
                0.0,
                0.0,
                0.0,
                other.confidence,
                other.source_id,
                other.as_of,
                f"{what}{f' „{name}”' if name else ''} {_n(other.value)} km — {hint}. "
                "Nie jest punktem przyłączenia OSD, więc bez punktów w ocenie.",
                other.value,
            )
        )

    items.append(
        _scored(
            "grid_n1",
            "grid",
            LINE_ROUTES_LABEL,
            f.independent_110_lines_near,
            GRID_N1_MAX,
            lambda n: (
                GRID_N1_MAX if n >= 2 else 0.0,
                line_routes_text(n, g.two_independent_110_lines_within_km),
            ),
            "liczba linii 110 kV w pobliżu",
        )
    )

    node_max = GRID_NODE_MAX_LARGE if large else GRID_NODE_MAX
    items.append(
        _scored(
            "grid_node",
            "grid",
            "Węzeł 220/400 kV PSE w pobliżu",
            f.dist_node_220_400_km,
            node_max,
            lambda d: (
                (
                    node_max,
                    f"Węzeł 220/400 kV w odległości {_n(d)} km (≤ {_n(g.node_220_400_km_bonus, 0)} km)."
                    + (" Duży kampus – to ważny atut." if large else ""),
                )
                if d <= g.node_220_400_km_bonus
                else (
                    0.0,
                    f"Najbliższy węzeł 220/400 kV: {_n(d)} km (> {_n(g.node_220_400_km_bonus, 0)} km)."
                    + (" Dla dużego kampusu to poważna słabość." if large else ""),
                )
            ),
            "odległość do węzła 220/400 kV",
        )
    )

    items.append(
        _scored(
            "grid_planned_station",
            "grid",
            "Planowana stacja odbiorcza PSE",
            f.dist_pse_planned_station_km,
            GRID_PLANNED_STATION_MAX,
            lambda d: (
                (GRID_PLANNED_STATION_MAX, f"Planowana stacja odbiorcza PSE w odległości {_n(d)} km.")
                if d <= g.planned_pse_load_station_km_bonus
                else (
                    0.0,
                    f"Najbliższa planowana stacja PSE: {_n(d)} km (> {_n(g.planned_pse_load_station_km_bonus, 0)} km).",
                )
            ),
            "planowane stacje odbiorcze PSE",
        )
    )

    # All three DSO tables are for loads, not generation (checked 06.12.2026, docs/SOURCES.md). Enea's map
    # covers only MV/LV customers, so its value says nothing about a 110 kV connection.
    headroom = f.published_gpz_headroom_mw
    station = published_gpz_text(f.published_gpz.value if f.published_gpz else None)
    station_note = f" {station}" if station else ""
    enea_note = (
        " Enea podaje moc tylko dla odbiorców SN/nN, nie dla przyłączy 110 kV."
        if headroom is not None and headroom.source_id == "enea"
        else ""
    )
    items.append(
        _scored(
            "grid_headroom",
            "grid",
            "Opublikowana moc w pobliskim GPZ",
            headroom,
            g.published_gpz_headroom_bonus,
            # Scaled to the project target (C4, owner's decision 07.12.2026): 16 MW of a 60 MW target earns 16/60 of
            # the points. Before, any value above 0 MW earned all of them.
            lambda mw: (
                (
                    g.published_gpz_headroom_bonus * min(mw / cfg.target.target_mw, 1.0),
                    f"OSD publikuje {_n(mw)} MW dostępnej mocy odbiorczej (dla odbiorców, nie dla źródeł) w GPZ lub "
                    "jego grupie. Operator podaje ją jako szacunek. To sygnał rezerwy, nie odpowiedź dla "
                    f"{_n(cfg.target.target_mw, 0)} MW. Punkty proporcjonalnie do celu projektu."
                    + enea_note
                    + station_note,
                )
                if mw > 0
                else (
                    0.0,
                    "OSD publikuje brak wolnej mocy odbiorczej w pobliskim GPZ." + enea_note + station_note,
                )
            ),
            "opublikowana moc OSD dla pobliskiego GPZ",
        )
    )

    items.append(
        _scored(
            "grid_odb",
            "grid",
            "Wpisy ODB PSE w pobliżu (popyt)",
            f.dist_pse_odb_km,
            GRID_ODB_MAX,
            lambda d: (
                (
                    GRID_ODB_MAX,
                    f"Wydane warunki PSE dla odbiorców w odległości {_n(d)} km – sygnał popytu (i konkurencji).",
                )
                if d <= g.pse_odb_nearby_km
                else (
                    0.0,
                    f"Brak wpisów ODB w promieniu {_n(g.pse_odb_nearby_km, 0)} km (najbliższy: {_n(d)} km).",
                )
            ),
            "wykaz ODB PSE",
        )
    )

    items.append(
        _scored(
            "grid_brownfield",
            "grid",
            "Teren przemysłowy z własną stacją 110 kV",
            f.powered_brownfield,
            g.powered_brownfield_bonus,
            lambda yes: (
                (
                    g.powered_brownfield_bonus,
                    "Teren z własną stacją (nie OSD/PSE): istniejące przyłącze może nadawać się do ponownego użycia.",
                )
                if yes
                else (0.0, "Nie wykryto własnej stacji na terenie.")
            ),
            "wykrywanie stacji na terenach przemysłowych",
        )
    )

    items.append(
        _scored(
            "grid_closed",
            "grid",
            "Zamknięta rozdzielnia PSE w pobliżu (współdzielenie pól)",
            f.closed_switchyard_nearby,
            0.0,
            lambda yes: (
                (
                    -g.closed_switchyard_penalty,
                    "W pobliżu jest rozdzielnia PSE z listy zamkniętych. To nie jest ślepy zaułek: PSE współdzieli pola "
                    "(kilku odbiorców na jednym polu), więc do weryfikacji w PSE.",
                )
                if yes
                else (0.0, "Brak zamkniętych rozdzielni PSE w pobliżu.")
            ),
            "lista zamkniętych rozdzielni PSE",
            missing_upside=0.0,
        )
    )
    return items


_ZONING_LABEL = {
    ZoningKind.MPZP_PRODUCTION: "MPZP z przeznaczeniem produkcyjno-usługowym",
    ZoningKind.PLAN_OGOLNY_SG: "plan ogólny: strefa gospodarcza (SP)",
    ZoningKind.PROCEDURE_IN_PROGRESS: "procedura planistyczna w toku",
    ZoningKind.UNKNOWN: "brak planu w rejestrze (nieznane, nie złe)",
    ZoningKind.OTHER: "inne przeznaczenie",
}


def _zoning_items(f: SiteFeatures, cfg: ScoringConfig) -> list[_Draft]:
    z = cfg.zoning
    table = {
        ZoningKind.MPZP_PRODUCTION: z.mpzp_production,
        ZoningKind.PLAN_OGOLNY_SG: z.plan_ogolny_SG,
        ZoningKind.PROCEDURE_IN_PROGRESS: z.procedure_in_progress,
        ZoningKind.UNKNOWN: z.unknown,
        ZoningKind.OTHER: z.other,
    }
    if f.zoning is None:
        # Per the config an unknown zoning is worth `zoning.unknown` points (the register is incomplete), but it is
        # still a gap in our knowledge, so it counts as missing for completeness and the upside assumes MPZP.
        return [
            _Draft(
                "zoning", "zoning", "Przeznaczenie terenu", table[ZoningKind.UNKNOWN], 100.0, table[ZoningKind.MPZP_PRODUCTION],
                Confidence.MISSING, None, None,
                f"Brak danych o planie. Brak planu oznacza „nieznane”, nie „złe”: {_n(table[ZoningKind.UNKNOWN], 0)}% maksymalnej punktacji za przeznaczenie. "
                "Zapytaj gminę o MPZP / plan ogólny.",
                ZoningKind.UNKNOWN.value,
            )
        ]  # fmt: skip
    kind = f.zoning.value
    pts = table[kind]
    outside_ouz = (
        kind is ZoningKind.PLAN_OGOLNY_SG
        and f.planning_path is not None
        and f.planning_path.value == PATH_MPZP_OR_ZPI
    )
    if outside_ouz:
        pts = z.zone_allows_dc_outside_ouz
    unknown = kind is ZoningKind.UNKNOWN
    conf = Confidence.MISSING if unknown else f.zoning.confidence
    # An unknown zoning has no source: the fact may carry the layer that was looked at (an OSM industrial area, an
    # empty register), but nothing there says what the land is zoned for, and "źródło: osm_power" would suggest it does.
    source, as_of = (None, None) if unknown else (f.zoning.source_id, f.zoning.as_of)
    return [
        _Draft(
            "zoning", "zoning", "Przeznaczenie terenu", pts, 100.0, table[ZoningKind.MPZP_PRODUCTION] if conf is Confidence.MISSING else pts,
            conf, source, as_of,
            f"{_ZONING_LABEL[kind].capitalize()}: {_n(pts, 0)}% maksymalnej punktacji za przeznaczenie."
            + (" Teren poza OUZ i bez MPZP: ścieżka to MPZP lub ZPI (12–24 miesiące), nie decyzja WZ." if outside_ouz else ""),
            kind.value,
        )
    ]  # fmt: skip


def _land_items(f: SiteFeatures, cfg: ScoringConfig, spare_ha: float = 0.0) -> list[_Draft]:
    lo, hi = cfg.target.ha_ideal
    split = cfg.target.large_site_split_ha
    land = cfg.land

    def size(ha: float) -> tuple[float, str]:
        if ha < cfg.target.ha_min:
            return 0.0, f"{_n(ha)} ha to mniej niż minimum {_n(cfg.target.ha_min, 0)} ha."
        if lo <= ha <= hi:
            return LAND_SIZE_MAX, f"{_n(ha)} ha mieści się w idealnym przedziale {_n(lo, 0)}–{_n(hi, 0)} ha."
        if ha <= split:
            frac = ramp_down(ha, hi, split)
            return (
                25.0 + 10.0 * frac,
                f"{_n(ha)} ha to więcej niż idealne {_n(hi, 0)} ha, ale nadal do zagospodarowania.",
            )
        return (
            20.0,
            f"{_n(ha)} ha to duży teren (> {_n(split, 0)} ha): do podziału, sugerowana działka 10–30 ha przy sieci.",
        )

    def compact(c: float) -> tuple[float, str]:
        pts = (
            0.0
            if c <= land.compactness_min
            else LAND_COMPACT_MAX * (c - land.compactness_min) / (1 - land.compactness_min)
        )
        return (
            pts,
            f"Zwartość kształtu {_n(c, 2)} (minimum {_n(land.compactness_min, 2)}); im bliżej 1, tym łatwiej zabudować.",
        )

    def parcels(n: int) -> tuple[float, str]:
        pts = LAND_PARCELS_MAX * ramp_down(n, land.parcels_full, land.parcels_zero)
        return (
            pts,
            f"{n} {_plural(n, 'działka ewidencyjna', 'działki ewidencyjne', 'działek ewidencyjnych')} (pełne punkty do {land.parcels_full}, zero od {land.parcels_zero}); mniej działek to zwykle mniej właścicieli.",
        )

    def expansion(ha: float) -> tuple[float, str]:
        pts = min(LAND_EXPANSION_MAX, ha / 10.0 * land.expansion_ha_bonus_per_10ha)
        near = ha - spare_ha
        neighbours = (
            f"{_n(near)} ha sąsiednich działek ewidencyjnych (do {_n(EXPANSION_GAP_M, 0)} m od terenu)"
        )
        unchecked = "Przeznaczenie i dostępność do kupienia sąsiednich działek nie są sprawdzone."
        if spare_ha > 0:
            own = f"{_n(spare_ha)} ha własnego terenu ponad cel {_n(cfg.target.target_mw, 0)} MW"
            tail = f" oraz {neighbours}. {unchecked}" if near > 0 else "."
            return pts, f"{_n(ha)} ha rezerwy na rozbudowę: {own}{tail}"
        return pts, f"{neighbours} jako rezerwa na rozbudowę. {unchecked}"

    # Reserve = the site's own land beyond the target project plus the neighbouring parcels (a separate area),
    # so nothing is counted twice. Only the neighbours are unverified, so they set the confidence.
    exp = f.expansion_ha
    if spare_ha > 0 and f.area_ha is not None:
        base = exp or f.area_ha
        exp = Fact(spare_ha + (exp.value if exp else 0.0), base.source_id, base.as_of, base.confidence)

    return [
        _scored("land_size", "land", "Wielkość terenu", f.area_ha, LAND_SIZE_MAX, size, "powierzchnia terenu"),
        _scored("land_compactness", "land", "Kształt (zwartość)", f.compactness, LAND_COMPACT_MAX, compact, "geometria terenu"),
        _scored("land_parcels", "land", "Liczba działek", f.parcel_count, LAND_PARCELS_MAX, parcels, "liczba działek ewidencyjnych"),
        _scored("land_expansion", "land", "Rezerwa na rozbudowę", exp, LAND_EXPANSION_MAX, expansion, "teren do rozbudowy"),
    ]  # fmt: skip


def _connectivity_items(f: SiteFeatures, cfg: ScoringConfig) -> list[_Draft]:
    c = cfg.connectivity
    return [
        _scored(
            "conn_telecom", "connectivity", "Węzeł telekomunikacyjny w pobliżu", f.dist_telecom_node_km, CONN_TELECOM_MAX,
            lambda d: (
                CONN_TELECOM_MAX * ramp_down(d, c.telecom_node_km_full, c.telecom_node_km_zero),
                f"Najbliższy węzeł telekomunikacyjny: {_n(d)} km (pełne punkty do {_n(c.telecom_node_km_full, 0)} km, zero od {_n(c.telecom_node_km_zero, 0)} km). To przybliżenie dostępności światłowodu.",
            ),
            "węzły telekomunikacyjne (UKE)",
        ),
        _scored(
            "conn_city", "connectivity", "Odległość do dużego miasta", f.dist_big_city_km, CONN_CITY_MAX,
            lambda d: (
                CONN_CITY_MAX * ramp_down(d, c.city_km_full, c.city_km_zero),
                f"Najbliższe duże miasto: {_n(d, 0)} km (pełne punkty do {_n(c.city_km_full, 0)} km, zero od {_n(c.city_km_zero, 0)} km).",
            ),
            "odległość do dużych miast",
        ),
    ]  # fmt: skip


# Legal basis NOT confirmed: the assumption is that the PSI income-tax exemption does not cover land with a
# documented mineral deposit (investment in a Polish Investment Zone must not collide with mining rights). The
# reason says "do weryfikacji" and the rule sits behind `bonus.deposit_cancels_psi`; confirm with KSSSE.
PSI_DEPOSIT_REASON_PL = (
    "Obszar złoża kopaliny — zwolnienie CIT w PSI prawdopodobnie wyłączone, do weryfikacji z KSSSE."
)


def _bonus_items(f: SiteFeatures, cfg: ScoringConfig) -> list[_Draft]:
    b = cfg.bonus
    deposit = f.deposit_overlap_pct
    deposit_cancels_psi = b.deposit_cancels_psi and deposit is not None and deposit.value > 0
    psi_fact = f.psi_aid_pts
    if deposit_cancels_psi and deposit is not None:
        # The bonus is a known 0 even when the aid map has no entry for the gmina.
        psi_fact = Fact(
            psi_fact.value if psi_fact else 0.0, deposit.source_id, deposit.as_of, deposit.confidence
        )
    return [
        _scored(
            "bonus_heat", "bonus", "Sieć ciepłownicza w pobliżu", f.dist_heat_network_km, b.heat_network_pts,
            lambda d: (
                (b.heat_network_pts, f"Sieć ciepłownicza w odległości {_n(d)} km: możliwy odzysk ciepła (EED art. 26).")
                if d <= b.heat_network_km
                else (0.0, f"Najbliższa sieć ciepłownicza: {_n(d)} km (> {_n(b.heat_network_km, 0)} km).")
            ),
            "sieci ciepłownicze",
        ),
        _scored(
            "bonus_psi", "bonus", "Pomoc regionalna (PSI)", psi_fact, b.psi_aid_max_pts,
            lambda pts: (
                (0.0, PSI_DEPOSIT_REASON_PL)
                if deposit_cancels_psi
                else (max(0.0, min(pts, b.psi_aid_max_pts)), f"Pomoc regionalna w gminie (mapa 2022–2027, skala do {_n(b.psi_aid_full_pct, 0)} %): {_n(pts)} z {_n(b.psi_aid_max_pts, 0)} pkt.")
            ),
            "mapa pomocy regionalnej",
        ),
        _scored(
            "bonus_res", "bonus", "Źródła OZE w pobliżu", f.dist_res_cluster_km, b.res_cluster_pts,
            lambda d: (
                (b.res_cluster_pts, f"Skupisko OZE w odległości {_n(d)} km.")
                if d <= b.res_cluster_km
                else (0.0, f"Najbliższe skupisko OZE: {_n(d)} km (> {_n(b.res_cluster_km, 0)} km).")
            ),
            "generatory OZE",
        ),
        _scored(
            "bonus_env", "bonus", "Decyzja środowiskowa", f.env_decision_found, b.env_decision_found,
            lambda yes: ((b.env_decision_found, "Znaleziono decyzję środowiskową dla terenu.") if yes else (0.0, "Nie znaleziono decyzji środowiskowej.")),
            "decyzje środowiskowe", missing_upside=0.0,
        ),
        _scored(
            "bonus_seller", "bonus", "Sprzedający publiczny", f.public_seller, b.public_seller,
            lambda yes: ((b.public_seller, "Sprzedający to podmiot publiczny (prostsza transakcja).") if yes else (0.0, "Sprzedający nie jest podmiotem publicznym.")),
            "informacja o sprzedającym", missing_upside=0.0,
        ),
    ]  # fmt: skip


def _penalty_items(f: SiteFeatures, cfg: ScoringConfig, *, housing_filter: bool = False) -> list[_Draft]:
    """`housing_filter`: the housing hard filter already takes its points, so the band takes none on top."""
    p = cfg.penalties

    def flag(
        key: str, label: str, fact: Fact[bool] | None, pts: float, yes: str, no: str, what: str
    ) -> _Draft:
        return _scored(
            key,
            "penalty",
            label,
            fact,
            0.0,
            lambda v: (-pts, yes) if v else (0.0, no),
            what,
            missing_upside=0.0,
        )

    def share(
        key: str,
        label: str,
        fact: Fact[float] | None,
        pts: float,
        threshold: float,
        yes: str,
        no: str,
        what: str,
    ) -> _Draft:
        return _scored(
            key,
            "penalty",
            label,
            fact,
            0.0,
            lambda v: (-pts, yes.format(v=_n(v, 0))) if v > threshold else (0.0, no),
            what,
            missing_upside=0.0,
        )

    # Below `residential_within_m` the hard filter decides on the clear area; a site it does not touch
    # is penalised like one in the 150-400 m band. One rule takes points for housing, never both.
    hi = RESIDENTIAL_PENALTY_M
    return [
        share("pen_flood_02", "Strefa zalewowa 0,2%", f.flood_0_2_pct, p.flood_0_2pct, 0.0, "{v}% terenu w strefie zagrożenia powodziowego 0,2%.", "Teren poza strefą 0,2%.", "mapy zagrożenia powodziowego"),
        flag("pen_landscape", "Park krajobrazowy / OChK", f.landscape_park_or_ochk, p.landscape_park_or_ochk, "Teren w parku krajobrazowym lub obszarze chronionego krajobrazu.", "Poza parkami krajobrazowymi i OChK.", "formy ochrony przyrody"),
        share("pen_mining_terrain", "Teren górniczy", f.mining_terrain_pct, p.mining_terrain, 0.0, "{v}% terenu w terenie górniczym.", "Poza terenami górniczymi.", "tereny górnicze"),
        share("pen_mineral_deposit", "Złoże kopaliny", f.deposit_overlap_pct, p.mineral_deposit, 0.0, "{v}% terenu na udokumentowanym złożu kopaliny (MIDAS).", "Brak udokumentowanych złóż kopalin pod terenem.", "złoża kopalin"),
        share("pen_soil_iii", "Gleby klasy III", f.soil_class_iii_pct, p.soil_class_III_pct_over_30, SOIL_III_PENALTY_THRESHOLD_PCT, "{v}% terenu to gleby klasy III (próg 30%).", "Mało gleb klasy III.", "klasy gleb (poziom 2: nie sprawdzono jeszcze)"),
        _scored(
            "pen_residential", "penalty", f"Zabudowa mieszkaniowa do {_n(hi, 0)} m", f.residential_min_m, 0.0,
            lambda m: (
                (0.0, "Kara za bliskość zabudowy jest już policzona w filtrze zabudowy mieszkaniowej.")
                if housing_filter
                else (-p.residential_near, f"Zabudowa mieszkaniowa w odległości {_n(m, 0)} m (poniżej {_n(hi, 0)} m): ryzyko sprzeciwu mieszkańców.")
                if m < hi
                else (0.0, f"Najbliższa zabudowa mieszkaniowa: {_n(m, 0)} m.")
            ),
            "zabudowa mieszkaniowa", missing_upside=0.0,
        ),
        flag("pen_gas", "Strefa gazociągu", f.gas_pipeline_zone, p.gas_pipeline_zone, "Gazociąg z mapy OSM przy terenie: prawdopodobna strefa kontrolowana.", "Brak gazociągu w danych OSM (dane niepełne, do sprawdzenia u operatora).", "gazociągi"),
        flag("pen_airport", "Obszar ograniczeń lotniska (OLS)", f.airport_ols, p.airport_ols, "Teren w promieniu powierzchni ograniczających lotniska (wg pasa startowego z OSM).", "Brak pasa startowego w OSM w promieniu powierzchni ograniczających.", "obszary ograniczeń lotnisk"),
    ]  # fmt: skip


# --------------------------------------------------------------------------- hard filters


def evaluate_hard_filters(
    f: SiteFeatures, cfg: ScoringConfig, *, usable_ha: float | None = None
) -> tuple[list[Exclusion], list[bool]]:
    """Returns triggered filters and, per filter, whether its input data was available (for completeness)."""
    hf = cfg.hard_filters
    triggered: list[Exclusion] = []
    known: list[bool] = []

    def record(key: str, available: bool, reason: str | None) -> None:
        known.append(available)
        if reason:
            spec = hf[key]
            triggered.append(Exclusion(key, reason, spec.mode, spec.penalty_points))

    ha_min = cfg.target.ha_min
    area = f.area_ha
    net = net_area_ha(f) if usable_ha is None else usable_ha

    def over(key: str, fact: Fact[float] | None, what: str, *, net_area: bool = False) -> None:
        """`net_area`: an overlap that leaves `ha_min` or more outside every such layer is built around, not
        excluded. The filter's `min_ha`: a smaller overlap is a geometry sliver and does not fire. With the site
        area unknown the share alone decides."""
        threshold = hf[key].threshold_pct or 0.0
        min_ha = hf[key].min_ha
        reason = None
        if fact is not None and fact.value > threshold:
            reason = f"{what}: {_n(fact.value, 0)}% terenu (próg {_n(threshold, 0)}%)"
            if min_ha is not None and area is not None:
                overlap_ha = area.value * fact.value / 100
                reason = (
                    None
                    if overlap_ha < min_ha
                    else f"{what}: {_n(overlap_ha, 2)} ha ({_n(fact.value)}% terenu), wyklucza każde nakładanie się"
                )
            if net_area and net is not None and reason is not None:
                tiny_forest = (
                    key == "forest_pct_over"
                    and area is not None
                    and (area.value * fact.value / 100 < FOREST_MIN_HA)
                )
                if tiny_forest or net >= ha_min:
                    reason = None
                else:
                    reason = (
                        f"{what}: {_n(fact.value, 0)}% terenu; poza lasem, strefą zalewową, Naturą 2000 "
                        f"i obszarem górniczym zostaje {_n(net)} ha (< {_n(ha_min, 0)} ha)"
                    )
        record(key, fact is not None, reason)

    # No area means the minimum cannot be shown to hold, so the site is excluded (missing area is not "small").
    area_reason = None
    if area is None:
        area_reason = f"nieznana powierzchnia, nie da się sprawdzić minimum {_n(ha_min, 0)} ha"
    elif area.value < ha_min:
        area_reason = f"za mała powierzchnia ({_n(area.value, 3)} ha < {_n(ha_min, 0)} ha)"
    record("area_below_min", area is not None, area_reason)
    # Natura 2000, park, reserve: any overlap past a sliver excludes, never built around (TAK Partners, 16.12.2026).
    over("protected_nature_pct_over", f.protected_nature_pct, "Natura 2000, park narodowy lub rezerwat")
    over("flood_10_or_1_pct", f.flood_10_or_1_pct, "strefa zalewowa 10% lub 1%", net_area=True)
    over("mining_area_active", f.mining_area_pct, "obszar górniczy", net_area=True)
    over("forest_pct_over", f.forest_pct, "las", net_area=True)
    over("soil_class_I_II_pct_over", f.soil_class_i_ii_pct, "gleby klas I–II")
    heritage = f.on_heritage_register
    record(
        "heritage_register",
        heritage is not None,
        "obiekt w rejestrze zabytków" if heritage and heritage.value else None,
    )
    # Housing too close: excluded when less than `ha_min` of the site lies `threshold_m` or more from every
    # residential building. Distance from the edge alone would exclude a large site for one house at its fence.
    min_m = hf["residential_within_m"].threshold_m or 150.0
    clear = f.residential_clear_ha
    near_m = f.residential_min_m
    record(
        "residential_within_m",
        clear is not None,
        f"zabudowa mieszkaniowa: tylko {_n(clear.value)} ha terenu dalej niż {_n(min_m, 0)} m od budynków "
        f"mieszkalnych (< {_n(ha_min, 0)} ha)"
        + (f"; najbliższy budynek {_n(near_m.value, 0)} m" if near_m else "")
        if clear and clear.value < ha_min
        else None,
    )
    return triggered, known


# --------------------------------------------------------------------------- scoring


def _clip(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def _without_non_finite(f: SiteFeatures) -> SiteFeatures:
    """Non-finite numbers (NaN, inf) become missing data: they would otherwise pass every threshold as a real value."""
    bad = {
        fld.name
        for fld in fields(f)
        if (fact := getattr(f, fld.name)) is not None
        and isinstance(fact.value, float)
        and not math.isfinite(fact.value)
    }
    return replace(f, **dict.fromkeys(bad)) if bad else f


def score_site(features: SiteFeatures, cfg: ScoringConfig, *, usable_ha: float | None = None) -> SiteScore:
    f = _without_non_finite(features)
    est_mw, project_mw, spare_ha = (
        project_capacity(f.area_ha.value, cfg.target) if f.area_ha else (None, None, None)
    )
    large = _is_large_campus(cfg.target)
    split = f.area_ha is not None and f.area_ha.value > cfg.target.large_site_split_ha

    drafts: dict[str, list[_Draft]] = {
        "grid": _grid_items(f, cfg),
        "zoning": _zoning_items(f, cfg),
        "land": _land_items(f, cfg, spare_ha or 0.0),
        "connectivity": _connectivity_items(f, cfg),
        "bonus": _bonus_items(f, cfg),
    }
    weights = cfg.weights.model_dump()

    items: list[ScoreItem] = []
    categories: list[CategoryScore] = []
    total = upside_total = 0.0
    for cat in CATEGORIES:
        cat_items = drafts[cat]
        # The bonus category is already in final-score points and capped at its weight; the others are 0..100.
        cap = weights[cat] if cat == "bonus" else 100.0
        base_scale = 1.0 if cat == "bonus" else weights[cat] / 100.0

        def scale(raws: list[float], *, cap: float = cap, base_scale: float = base_scale) -> float:
            """Scale factor for the positive items; penalties always use `base_scale` unchanged."""
            positive = sum(r for r in raws if r > 0)
            negative = sum(r for r in raws if r < 0)
            net = _clip(positive + negative, 0.0, cap)
            # When the positives overflow the cap, shrink only them so displayed items add up to the total.
            shrink = (cap - negative) / positive if positive > 0 and positive + negative > cap else 1.0
            return base_scale * min(1.0, shrink) if net > 0 else base_scale

        s_act = scale([d.raw for d in cat_items])
        s_up = scale([d.upside_raw for d in cat_items])

        def shown(raw: float, pos_scale: float, *, base_scale: float = base_scale) -> float:
            return raw * (pos_scale if raw > 0 else base_scale)

        cat_pts = _clip(sum(d.raw for d in cat_items), 0.0, cap) * base_scale
        cat_up = _clip(sum(d.upside_raw for d in cat_items), 0.0, cap) * base_scale
        cat_max = cap * base_scale
        categories.append(CategoryScore(cat, cat_pts, cat_max, cat_up))
        total += cat_pts
        upside_total += cat_up
        for d in cat_items:
            items.append(
                ScoreItem(
                    d.key,
                    d.category,
                    d.label_pl,
                    shown(d.raw, s_act),
                    d.max_raw * base_scale,
                    shown(d.upside_raw, s_up),
                    d.confidence,
                    d.source_id,
                    d.as_of,
                    d.explanation_pl,
                    d.value,
                )
            )

    exclusions, hf_known = evaluate_hard_filters(f, cfg, usable_ha=usable_ha)
    housing_filter = any(e.key == "residential_within_m" and e.mode == "penalty" for e in exclusions)
    penalties = _penalty_items(f, cfg, housing_filter=housing_filter)
    pen_total = sum(d.raw for d in penalties)  # negative or zero
    items.extend(
        ScoreItem(
            d.key,
            d.category,
            d.label_pl,
            d.raw,
            0.0,
            d.upside_raw,
            d.confidence,
            d.source_id,
            d.as_of,
            d.explanation_pl,
            d.value,
        )
        for d in penalties
    )

    soft = sum(e.penalty_points for e in exclusions if e.mode == "penalty")
    excluded = any(e.mode == "exclude" for e in exclusions)

    score = _clip(total + pen_total - soft, 0.0, 100.0)
    upside = _clip(upside_total + sum(d.upside_raw for d in penalties) - soft, 0.0, 100.0)
    if f.area_ha is None:
        # Without an area the site cannot be sized, so no upside beyond the score is claimed (it was 100 before).
        upside = score

    known_flags = [
        it.confidence is not Confidence.MISSING
        for it in items
        if it.key not in NO_SOURCE_ITEMS or it.confidence is not Confidence.MISSING
    ] + hf_known
    for no_source in (f.soil_class_i_ii_pct, f.on_heritage_register):
        if no_source is None:
            known_flags.remove(False)  # that filter's own gap
    completeness = sum(known_flags) / len(known_flags) if known_flags else 0.0

    if f.published_gpz_headroom_mw is not None:
        badge = GridBadge.PUBLISHED
    elif any(x is not None for x in (f.dist_line110_km, f.dist_gpz110_km, f.dist_node_220_400_km)):
        badge = GridBadge.PROXY
    else:
        badge = GridBadge.NONE

    flags: list[str] = []
    if large:
        flags.append(
            f"Duży kampus (cel {_n(cfg.target.target_mw, 0)} MW > {_n(cfg.target.large_campus_mw, 0)} MW): potrzebny węzeł 220/400 kV."
        )
    if split:
        flags.append("Duży teren, do podziału: sugerowana działka 10–30 ha najbliżej sieci.")
    # The comparison uses the same one-decimal figure the text prints, so the flag never reads "60 MW < 60 MW".
    shown_mw = None if est_mw is None else round(est_mw, 1)
    if shown_mw is not None and shown_mw < cfg.target.mw_min:
        flags.append(f"Szacowana moc {_n(shown_mw)} MW jest poniżej minimum {_n(cfg.target.mw_min, 0)} MW.")

    return SiteScore(
        score=score,
        upside_score=max(upside, score),
        completeness=completeness,
        excluded=excluded,
        exclusions=exclusions,
        categories=categories,
        items=items,
        estimated_mw=est_mw,
        project_mw=project_mw,
        spare_ha=spare_ha,
        large_campus=large,
        split_suggested=split,
        grid_badge=badge,
        flags_pl=flags,
    )
