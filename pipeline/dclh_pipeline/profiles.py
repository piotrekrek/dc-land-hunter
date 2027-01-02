"""Investor profiles ("DC budowane" / "DC kontenerowe"): a verdict lens on the site features behind the score.

Blockers come from data we have. What we have no data for is never treated as a pass: it is listed as
something to check, and when it decides the answer (zoning, area) the verdict is `manual`.
See docs/SCORING.md.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, fields, replace
from datetime import date, datetime
from enum import StrEnum
from typing import Any
from zoneinfo import ZoneInfo

from dclh_pipeline.config import ProfilesConfig, ProfileSpec
from dclh_pipeline.model.provenance import Confidence
from dclh_pipeline.scoring.engine import net_area_ha, ramp_down
from dclh_pipeline.scoring.types import (
    GMINA_PLAN_IN_FORCE,
    GMINA_PLAN_NONE,
    IN_OUZ_PARTIAL,
    PATH_MPZP_OR_ZPI,
    Exclusion,
    Fact,
    SiteFeatures,
    ZoningKind,
)

NEUTRAL = 50.0  # soft score of an input we have no data for
ROAD_ADJOINING_M = 25.0  # a public road this close runs along the plot
ROAD_FAR_M = 300.0  # beyond this a public road is no longer "near": access needs a road or an easement
HEIGHT_FLAG_M = 20.0  # a zone height limit at or below this may clash with generator stacks and cooling
SCORE_RANGE = "score_range"  # to-check key: what is unknown decides a threshold (`unknown_inputs: verify`)
ZONING_FROZEN = "zoning_frozen"  # to-check key: no MPZP found and the gmina has no plan ogólny
ROAD_UNKNOWN = "Dostęp do drogi publicznej (EGiB, księga wieczysta)"
WARSAW = ZoneInfo("Europe/Warsaw")
PHOTO_CHECK_PL = "sprawdź na zdjęciu satelitarnym"
PLANNING_RENT_YEARS = 5  # art. 36 ust. 4 upzp: renta when the plot is sold within 5 years of the MPZP


class Category(StrEnum):
    GREEN = "green"
    YELLOW = "yellow"
    RED = "red"
    MANUAL = "manual"


@dataclass(frozen=True)
class StationDistances:
    """The two nearest PSE 220/400 kV stations of a site in km (`sites.node_km`, `node2_km`) for PSE 100+.

    `linked` False: the distances are not stored yet (backfill pending): "unknown", not "none in range".
    `second_km` None on a linked site: the table holds no second station at all.
    """

    max_km: float
    linked: bool = False
    nearest_km: float | None = None
    second_km: float | None = None
    min_stations: int = 2  # `pse100.min_stations`: 1 drops the second-station rule
    # `pse100.single_station_max_km`: a nearest station this close is enough for "Warunkowo"; 0 = never.
    single_max_km: float = 0.0


@dataclass(frozen=True)
class Reason:
    key: str
    text_pl: str
    source_id: str | None = None
    as_of: datetime | None = None


@dataclass(frozen=True)
class ToCheck:
    key: str
    text_pl: str
    blocking: bool  # True: the verdict cannot be better than `manual` until this is known


@dataclass(frozen=True)
class ProfileVerdict:
    profile: str
    category: Category
    score: float  # 0-100 soft score; informative when the category is not red because of a blocker
    blockers: list[Reason] = field(default_factory=list)
    to_check: list[ToCheck] = field(default_factory=list)
    positives: list[Reason] = field(default_factory=list)
    # Hard filters in penalty mode that fired (a former deal-killer): the site stays listed, never green.
    red_flags: list[Reason] = field(default_factory=list)
    # The soft score with every input we have no data for at its worst and at its best; both equal `score`
    # when nothing is missing.
    score_low: float | None = None
    score_high: float | None = None
    # Why the verdict cannot be better than yellow whatever the score: keys of `to_check`, `positives` and
    # `red_flags`, in the order they were found.
    caps: list[str] = field(default_factory=list)


# Checks no data feed covers yet. Always shown, never blocking (docs/SCORING.md, "Profiles").
MANUAL_CHECKS = (
    ToCheck("closed_area", "Teren zamknięty lub jego strefa ochronna (MON)", False),
    ToCheck("mpzp_text", "Zapisy MPZP: zakaz obiektów kontenerowych lub tymczasowych, minima", False),
    ToCheck("title", "Tytuł prawny do nieruchomości (księga wieczysta)", False),
)  # fmt: skip


# The plan-text check names what each profile trips over; only the container profile builds temporary units.
MPZP_TEXT_PL = {
    "built": "Zapisy MPZP: ograniczenia zabudowy (wysokość, intensywność, minima)",
    "container": "Zapisy MPZP: zakaz obiektów kontenerowych lub tymczasowych, minima",
    "pse100": "Zapisy MPZP: ograniczenia zabudowy (wysokość, intensywność, minima)",
}


def _n(x: float, digits: int = 1) -> str:
    return f"{x:.{digits}f}".replace(".", ",")


def _pct(x: float) -> str:
    """A share of the site: "<1%" rather than a rounded "0%" for a small but real overlap."""
    return "<1%" if 0 < x < 1 else f"{_n(x, 0)}%"


def _ramp_up(value: float, zero: float, full: float) -> float:
    """0.0 at or below `zero`, 1.0 at or above `full`, linear in between (housing distance, headroom)."""
    return 1.0 - ramp_down(value, zero, full)


def penalty_flags(exclusions: Iterable[Exclusion | dict[str, Any]]) -> list[Reason]:
    """The score's hard filters that fired in penalty mode, as red-flag reasons (also from stored JSON)."""
    out = []
    for e in exclusions:
        key, mode, text = (
            (e.key, e.mode, e.reason_pl)
            if isinstance(e, Exclusion)
            else (e["key"], e["mode"], e["reason_pl"])
        )
        if mode == "penalty":
            out.append(Reason(key, text))
    return out


def _pse_stations(
    st: StationDistances | None, blockers: list[Reason], to_check: list[ToCheck], positives: list[Reason]
) -> bool:
    """The PSE 100+ grid rule: a station within `max_km` and a second independent one (owner 19.12.2026).

    One station within `single_max_km` passes too, with a warning (owner 2.01.2027): True caps at yellow.
    """
    if st is None or not st.linked:
        to_check.append(
            ToCheck("pse_stations", "Brak danych: odległość do stacji PSE 220/400 kV (do uzupełnienia)", True)
        )
        return False
    near, second, limit = st.nearest_km, st.second_km, st.max_km
    one_is_enough = st.single_max_km > 0 and near is not None and near <= st.single_max_km
    capped = False
    if near is None or near > limit:
        where = "brak" if near is None else f"najbliższa w {_n(near)} km"
        blockers.append(
            Reason("pse_stations", f"stacja PSE 220/400 kV dalej niż {_n(limit, 0)} km ({where})")
        )
    elif st.min_stations > 1 and (second is None or second > limit) and one_is_enough:
        capped = True
        positives.append(Reason("pse_stations", f"stacja PSE 220/400 kV w odległości {_n(near)} km"))
        where = "brak" if second is None else f"najbliższa w {_n(second)} km"
        to_check.append(
            ToCheck(
                "pse_second_station",
                f"Brak drugiej niezależnej stacji PSE 220/400 kV w promieniu {_n(limit, 0)} km ({where}): "
                "zapytaj PSE o zasilanie rezerwowe",
                False,
            )
        )
    elif st.min_stations > 1 and (second is None or second > limit):
        far = "druga dalej niż" if second is not None else "brak drugiej w promieniu"
        blockers.append(
            Reason(
                "pse_stations",
                f"brak drugiej niezależnej stacji PSE 220/400 kV w promieniu {_n(limit, 0)} km "
                f"(najbliższa: {_n(near)} km; {far} {_n(limit, 0)} km)",
            )
        )
    elif second is None or second > limit:  # only reachable when one station is enough
        positives.append(Reason("pse_stations", f"stacja PSE 220/400 kV w odległości {_n(near)} km"))
    else:
        positives.append(
            Reason(
                "pse_stations",
                f"dwie niezależne stacje PSE 220/400 kV w promieniu {_n(limit, 0)} km: "
                f"{_n(near)} km i {_n(second)} km",
            )
        )
    to_check.append(
        ToCheck(
            "pse_capacity",
            "Moc przyłączeniowa stacji PSE: brak danych publicznych (PSE nie publikuje jej dla odbiorów); "
            "warunki przyłączenia 3–4 lata",
            False,
        )
    )
    return capped


def profile_verdict(
    f: SiteFeatures,
    name: str,
    cfg: ProfilesConfig,
    flags: Sequence[Reason] = (),
    stations: StationDistances | None = None,
    *,
    usable_ha: float | None = None,
    shadow_grid: bool = False,
) -> ProfileVerdict:
    """`flags`: `penalty_flags` of the site's score. Each one caps the verdict at yellow (TAK rule: a former
    deal-killer is shown, never decided automatically, and never reads "Warto")."""
    spec = cfg.profiles[name]  # type: ignore[index]
    blockers: list[Reason] = []
    to_check: list[ToCheck] = [
        replace(c, text_pl=MPZP_TEXT_PL.get(name, c.text_pl)) if c.key == "mpzp_text" else c
        for c in MANUAL_CHECKS
    ]
    positives: list[Reason] = []
    caps: list[str] = []
    verify = (
        cfg.unknown_inputs == "verify" and not shadow_grid
    )  # the shadow run compares with the usual colour

    def reason(key: str, text: str, fact: Fact[object] | None) -> Reason:
        return Reason(key, text, fact.source_id if fact else None, fact.as_of if fact else None)

    def missing(key: str, what: str, *, blocking: bool = False) -> None:
        to_check.append(ToCheck(key, f"Brak danych: {what}", blocking))

    # --- area
    area = f.area_ha
    if area is None:
        missing("area", "powierzchnia terenu", blocking=True)
    elif area.value < spec.min_area_ha:
        blockers.append(
            reason(
                "area", f"za mała powierzchnia: {_n(area.value, 2)} ha < {_n(spec.min_area_ha, 2)} ha", area
            )
        )

    if name == "pse100" and _pse_stations(stations, blockers, to_check, positives):
        caps.append("pse_second_station")

    # --- shared hard filters: overlap with protected land
    hard = cfg.hard
    nature_pct = hard.protected_nature_pct_over
    overlaps = (
        ("nature", f.protected_nature_pct, nature_pct, "Natura 2000, park, rezerwat", "stref ochrony"),
        ("flood", f.flood_10_or_1_pct, hard.flood_pct_over, "strefa zalewowa 10% lub 1%", "strefy zalewowej"),
        ("forest", f.forest_pct, hard.forest_pct_over, "las", "lasów"),
        ("mining", f.mining_area_pct, hard.mining_area_pct_over, "obszar górniczy", "obszaru górniczego"),
    )  # fmt: skip
    # Flood, forest, mining: an overlap is built around while the net area (outside all four layers) still
    # meets the profile minimum: then it caps the verdict at yellow and is listed to check. Below the minimum,
    # or with the area unknown, it blocks. Nature always blocks (below).
    net = net_area_ha(f, hard.forest_min_ha) if usable_ha is None else usable_ha
    for key, fact, limit, what, missing_what in overlaps:
        if fact is None:
            missing(key, missing_what)
            caps.append(key)
        elif fact.value > limit:
            text = f"{what}: {_pct(fact.value)} terenu"
            if key == "nature":
                # Any overlap past a sliver blocks and is never built around (TAK Partners, owner 16.12.2026).
                if area is not None:
                    nature_ha = area.value * fact.value / 100
                    if nature_ha < hard.protected_nature_min_ha:
                        continue
                    text = f"{what}: {_n(nature_ha, 2)} ha ({_pct(fact.value)} terenu)"
                blockers.append(reason(key, text, fact))
                continue
            if key == "forest" and area is not None:
                forest_ha = area.value * fact.value / 100
                if forest_ha < hard.forest_min_ha:
                    continue
                text = f"{what}: {_n(forest_ha, 2)} ha ({_pct(fact.value)} terenu)"
            if net is not None and net >= spec.min_area_ha:
                to_check.append(
                    ToCheck(
                        key, f"{text}: wyłączyć z zabudowy, poza wyłączeniami zostaje {_n(net)} ha", False
                    )
                )
                caps.append(key)
            elif net is not None:
                blockers.append(reason(key, f"{text}; poza wyłączeniami zostaje {_n(net)} ha", fact))
            else:
                blockers.append(reason(key, text, fact))
    unknown_buildings = f.built_up_pct is None or f.built_free_ha is None
    built_up = _built_up(f, spec, hard.built_up_pct_over, blockers, to_check, ask_small_piece=name == "built")
    if built_up or (verify and unknown_buildings):
        caps.append("built_up")
    if f.cut_from_built_up is not None and f.cut_from_built_up.value:
        to_check.append(
            ToCheck(
                "built_neighbour",
                f"Wolna część zabudowanego terenu: {PHOTO_CHECK_PL}, czy nie jest to plac lub parking "
                "sąsiedniego zakładu",
                False,
            )
        )
        caps.append("built_neighbour")
    heritage = f.on_heritage_register
    if heritage is None:
        # No source feeds the register (docs/SCORING.md), so the gap is on every site: listed, but it does not
        # cap the verdict, or green could never be reached.
        missing("heritage", "rejestru zabytków")
    elif hard.heritage_register and heritage.value:
        blockers.append(reason("heritage", "obiekt w rejestrze zabytków", heritage))

    # --- road access: the distance is measured (BDOT10k); the legal right to use the road never is
    road = f.dist_public_road_m
    if road is None:
        to_check.append(ToCheck("road_access", ROAD_UNKNOWN, False))
        if verify:
            caps.append("road_access")
    elif road.value <= ROAD_ADJOINING_M:
        positives.append(reason("road", f"droga publiczna przy działce ({_n(road.value, 0)} m)", road))
        to_check.append(ToCheck("road_access", "Prawny dostęp do drogi: sprawdź w księdze wieczystej", False))
    elif road.value <= ROAD_FAR_M:
        to_check.append(
            ToCheck(
                "road_access",
                f"Najbliższa droga publiczna w {_n(road.value, 0)} m: dojazd może wymagać służebności "
                "(księga wieczysta)",
                False,
            )
        )
    else:
        to_check.append(
            ToCheck(
                "road_access",
                f"Najbliższa droga publiczna dopiero w {_n(road.value, 0)} m: "
                "dojazd wymaga drogi lub służebności",
                False,
            )
        )
        caps.append("road_access")

    # --- zoning: unknown is not bad (the register is incomplete), but it decides the answer
    z = f.zoning.value if f.zoning else None
    if z is ZoningKind.MPZP_PRODUCTION:
        positives.append(reason("zoning", "MPZP z funkcją produkcyjną lub usługową", f.zoning))
    elif z is ZoningKind.PLAN_OGOLNY_SG:
        positives.append(reason("zoning", "plan ogólny: strefa gospodarcza", f.zoning))
        if f.in_ouz is None:  # the register has no OUZ data for this gmina
            to_check.append(
                ToCheck(
                    "ouz",
                    "Czy działka leży w obszarze uzupełnienia zabudowy (OUZ); "
                    "bez OUZ ścieżka to MPZP lub ZPI",
                    False,
                )
            )
        caps.append("zoning")
    elif z is ZoningKind.OTHER:
        if spec.zoning_other == "block":
            blockers.append(
                reason("zoning", "przeznaczenie terenu nie jest produkcyjne ani usługowe", f.zoning)
            )
        else:
            to_check.append(
                ToCheck(
                    "zoning",
                    "Przeznaczenie terenu inne niż P/PU: sprawdź, czy plan dopuszcza usługi (symbol U)",
                    True,
                )
            )
    else:  # unknown, plan in procedure, or no zoning fact at all
        gmina = f.gmina_plan_ogolny
        frozen = gmina is not None and gmina.value == GMINA_PLAN_NONE  # its own key: the list filters on it
        to_check.append(ToCheck(ZONING_FROZEN if frozen else "zoning", _no_plan_text(f), True))

    # --- planning path after the plan ogólny reform (facts exist only where the register has the plan)
    if f.planning_path is not None and f.planning_path.value == PATH_MPZP_OR_ZPI:
        part = " (tylko część terenu leży w OUZ)" if f.in_ouz and f.in_ouz.value == IN_OUZ_PARTIAL else ""
        to_check.append(
            ToCheck(
                "planning_path",
                f"Poza OUZ{part} i bez MPZP: w gminie z planem ogólnym decyzja WZ jest wykluczona, "
                "jedyna ścieżka to MPZP lub ZPI (12–24 miesiące)",
                False,
            )
        )
    if f.plan_ogolny_act is not None:
        to_check.append(
            ToCheck(
                "plan_validity",
                f"Sprawdź, czy uchwała {f.plan_ogolny_act.value} o planie ogólnym została opublikowana "
                "w dzienniku urzędowym województwa i nie została unieważniona",
                False,
            )
        )
    rent = planning_rent_check(f, datetime.now(WARSAW).date())
    if rent is not None:
        to_check.append(rent)
    height = f.zone_max_height_m
    if height is not None and height.value <= HEIGHT_FLAG_M:
        to_check.append(
            ToCheck(
                "zone_height",
                f"Sprawdź kominy agregatów i chłodzenie względem limitu wysokości ({_n(height.value, 0)} m).",
                False,
            )
        )

    # --- soft score: input we have no data for counts 50 and is listed, never passed silently
    soft: list[tuple[float, float]] = []
    gaps: list[str] = []  # what is missing, in words
    below = above = 0.0  # what the gaps take off the score at their worst, and add at their best (× weight)

    def gap(weight: float, counted: float, what: str) -> None:
        nonlocal below, above
        below += weight * counted
        above += weight * (100.0 - counted)
        gaps.append(what)

    def add(weight: float, value: float | None, key: str, what: str, text: str | None) -> None:
        if weight == 0:  # not an input of this profile, so not a gap either
            return
        if value is None:
            soft.append((weight, 0.0 if shadow_grid and key in {"gpz110", "headroom"} else NEUTRAL))
            missing(key, what)
            gap(weight, soft[-1][1], what.split(" (")[0])
            return
        soft.append((weight, 100.0 * value))
        if text and value >= 0.8:
            positives.append(Reason(key, text))

    w = spec.weights
    h = f.residential_min_m
    add(w.housing, _ramp_up(h.value, spec.housing_m.min, spec.housing_m.full) if h else None, "housing",
        "odległość od zabudowy mieszkaniowej",
        f"zabudowa mieszkaniowa w odległości {_n(h.value, 0)} m" if h else None)  # fmt: skip
    g = f.dist_gpz110_km
    proximity = ramp_down(g.value, spec.gpz110_km.full, spec.gpz110_km.zero) if g else None
    unmeasured = 0.0
    if shadow_grid and g and proximity is not None:
        operator = f.dist_gpz110_operator_km
        known = ramp_down(operator.value, spec.gpz110_km.full, spec.gpz110_km.zero) if operator else 0.0
        nearest, proximity = proximity, max(known, proximity * 0.5)
        if operator is None:  # searched before the field existed: the colour uses the nearest GPZ, as v1 does
            unmeasured = w.gpz110 * 100.0 * (nearest - proximity)
    add(w.gpz110, proximity, "gpz110",
        "odległość do GPZ 110 kV",
        f"GPZ 110 kV w odległości {_n(g.value)} km" if g else None)  # fmt: skip
    hr = f.published_gpz_headroom_mw
    scope = "odbiorców SN/nN" if hr and hr.source_id == "enea" else "GPZ lub grupy GPZ"
    headroom_note = (
        f"szacunek dla {scope}: {_n(hr.value)} MW. Nie potwierdza możliwości przyłączenia na 110 kV"
        if hr
        else None
    )
    add(w.headroom, _ramp_up(hr.value, spec.headroom_mw.zero, spec.headroom_mw.full) if hr else None,
        "headroom", "opublikowana moc GPZ (szacunkowa, wiąże ekspertyza do warunków przyłączenia)",
        headroom_note)  # fmt: skip
    if w.pse_station and spec.pse_km is not None:  # its text and its gap are `_pse_stations`'s
        near = stations.nearest_km if stations is not None else None
        value = NEUTRAL / 100 if near is None else ramp_down(near, spec.pse_km.full, spec.pse_km.zero)
        soft.append((w.pse_station, 100.0 * value))
        if near is None:
            gap(w.pse_station, NEUTRAL, "odległość do stacji PSE")
    s1, s3 = f.soil_class_i_ii_pct, f.soil_class_iii_pct
    soil_share = (s1.value if s1 else 0.0) + (s3.value if s3 else 0.0) if (s1 or s3) else None
    add(w.soil, None if soil_share is None else max(0.0, 1.0 - soil_share / 100.0), "soil",
        "klasy gleb (poziom 2: nie sprawdzono jeszcze)", None)  # fmt: skip

    if w.soil and (s1 is None) != (s3 is None):
        # Half of the soil answer: the score counts the known classes only, which is the best case. Nothing
        # feeds I-II (docs/SCORING.md), so this gap is on every sampled site: listed, never in the range.
        if s1 is None:
            missing("soil_i_ii", "udział gleb klas I–II (znana tylko klasa III)")
        else:
            missing("soil_iii", "udział gleb klasy III (znane tylko klasy I–II)")

    total_w = sum(wt for wt, _ in soft)
    score = sum(wt * s for wt, s in soft) / total_w if total_w else NEUTRAL
    # The shadow score gives unpublished headroom no points; the colour keeps it neutral (unknown is not bad).
    unpublished = w.headroom * NEUTRAL / total_w if shadow_grid and hr is None and total_w else 0.0
    colour_score = score + unpublished + (unmeasured / total_w if total_w else 0.0)

    score_low = score - below / total_w if total_w else score
    score_high = score + above / total_w if total_w else score
    if flags:
        caps.append(flags[0].key)

    # --- category
    limits = cfg.thresholds
    if verify:  # only what is certain counts; a gap that decides a threshold is something to check
        colour_score = score_low
        for limit, name_pl in ((limits.yellow, "Warunkowo"), (limits.green, "Warto")):
            decides = score_low < limit <= score_high
            if decides and not blockers and (limit == limits.yellow or not caps):
                to_check.append(
                    ToCheck(
                        SCORE_RANGE,
                        f"Brakujące dane decydują o werdykcie „{name_pl}”: punktacja cząstkowa od "
                        f"{_n(score_low, 0)} do {_n(score_high, 0)} przy progu {_n(limit, 0)}. "
                        f"Sprawdź: {', '.join(gaps)}",
                        limit == limits.yellow,
                    )
                )
                break
    if blockers:
        category = Category.RED
    elif any(c.blocking for c in to_check):
        category = Category.MANUAL
    elif colour_score >= limits.green:
        category = Category.YELLOW if caps else Category.GREEN
    elif colour_score >= limits.yellow:
        category = Category.YELLOW
    else:
        category = Category.RED
    return ProfileVerdict(
        name,
        category,
        round(score, 1),
        blockers,
        to_check,
        positives[:3],
        list(flags),
        round(score_low, 1),
        round(score_high, 1),
        caps,
    )


def _built_up(
    f: SiteFeatures,
    spec: ProfileSpec,
    pct_over: float,
    blockers: list[Reason],
    to_check: list[ToCheck],
    *,
    ask_small_piece: bool,
) -> bool:
    """Existing buildings on the site (BDOT10k, any function). Adds a blocker or a check; True caps at yellow.

    Too much under buildings, or too little land clear of them, means a working business (a logistics park, a
    shop, a plant): red. A powered brownfield with that much on it is "Do weryfikacji" (a blocking check): its
    old halls may come down, but BDOT10k cannot tell a closed plant from a working one (owner, 19.12.2026).
    Any
    smaller share of buildings is someone's yard or farm: never "Warto" before a look at the photo.
    """
    pct, free = f.built_up_pct, f.built_free_ha
    if pct is None or free is None:
        to_check.append(ToCheck("built_up", f"Brak danych: zabudowy terenu ({PHOTO_CHECK_PL})", False))
        return False
    if pct.value <= 0:
        # No footprint, yet a neighbour's building or a gap between the parts can leave no piece of the
        # minimum size. A gap of up to 5 m is mostly a road, so a person decides (owner, 2.01.2027).
        large_enough = f.area_ha is not None and f.area_ha.value >= spec.min_area_ha
        if not (ask_small_piece and large_enough and free.value + 1e-8 < spec.min_area_ha):
            return False
        to_check.append(
            ToCheck(
                "clear_area",
                f"Największa spójna część wolna od zabudowy ma {_n(free.value, 2)} ha przy wymaganych "
                f"{_n(spec.min_area_ha, 0)} ha: sprawdź, czy części terenu da się połączyć (droga, rów) "
                "i jak blisko stoją budynki",
                True,
            )
        )
        return True
    text = f"teren zabudowany: {_pct(pct.value)} pod budynkami, wolne od zabudowy {_n(free.value)} ha"
    too_much = pct.value > pct_over or free.value < spec.min_area_ha
    brownfield = f.powered_brownfield is not None and f.powered_brownfield.value
    if too_much and not brownfield:
        blockers.append(Reason("built_up", f"{text} (działający zakład lub firma)", pct.source_id, pct.as_of))
        return False
    if too_much:
        to_check.append(
            ToCheck(
                "built_up",
                f"Teren przemysłowy z własną stacją i zabudową ({_pct(pct.value)} powierzchni, "
                f"wolne od zabudowy {_n(free.value)} ha): "
                "sprawdź, czy zakład działa i czy hale są do rozbiórki",
                True,
            )
        )
        return True
    to_check.append(
        ToCheck(
            "built_up",
            f"Na terenie stoją budynki ({_pct(pct.value)} powierzchni): {PHOTO_CHECK_PL}, "
            "czy teren nie jest użytkowany",
            False,
        )
    )
    return True


def planning_rent_check(f: SiteFeatures, today: date) -> ToCheck | None:
    """The planning-rent warning while the newest MPZP over the site is less than 5 years in force.

    Art. 36 ust. 4 upzp: when adopting or changing a plan miejscowy (MPZP, also a ZPI) raised the value and
    the owner sells within 5 years of it taking effect, the gmina may charge up to 30% of the increase. A plan
    ogólny is not a plan miejscowy, so it alone triggers nothing and is not checked here. Whether the value
    rose, and the rate in the plan, are for the gmina: hence a check, never a score change.
    """
    fact = f.mpzp_from
    if fact is None:
        return None
    try:
        since = date.fromisoformat(str(fact.value)[:10])
    except ValueError:
        return None
    try:
        until = since.replace(year=since.year + PLANNING_RENT_YEARS)
    except ValueError:  # 29 February
        until = since.replace(year=since.year + PLANNING_RENT_YEARS, day=28)
    if today >= until:
        return None
    return ToCheck(
        "planning_rent",
        f"Możliwa renta planistyczna – plan (MPZP) obowiązuje od {since:%d.%m.%Y} "
        f"(do 30% wzrostu wartości przez {PLANNING_RENT_YEARS} lat, do {until:%d.%m.%Y}): sprawdź stawkę "
        "w uchwale planu",
        False,
    )


def _no_plan_text(f: SiteFeatures) -> str:
    """What to check when no plan was found for the site. The gmina's plan ogólny decides how bad that is:
    without one the plot is frozen (no WZ, no new or changed MPZP) until the gmina adopts it. It stays "to
    check" and never blocks: an old MPZP may be missing from the register."""
    gmina = f.gmina_plan_ogolny
    if gmina is None:
        where = "MPZP i plan ogólny" if f.in_ouz is not None else "MPZP, plan ogólny i OUZ"
        return f"Brak planu miejscowego w rejestrze: sprawdź {where} w gminie"
    as_of = f" (rejestr, stan na {gmina.as_of:%d.%m.%Y})" if gmina.as_of else ""
    if gmina.value == GMINA_PLAN_IN_FORCE:
        return (
            f"Gmina ma plan ogólny{as_of}, ale strefy działki nie odczytano: "
            "sprawdź strefę planu ogólnego, OUZ i MPZP w gminie"
        )
    return (
        f"Brak planu miejscowego w rejestrze, a gmina nie ma planu ogólnego{as_of}: bez obowiązującego MPZP "
        "nie uzyska się dziś decyzji WZ ani nowego lub zmienionego MPZP. Sprawdź w gminie, czy działka ma "
        "MPZP i kiedy plan ogólny zostanie uchwalony"
    )


def features_from_detail(stored: dict[str, Any]) -> SiteFeatures:
    """Rebuild `SiteFeatures` from the `detail.features` JSON of a stored site, so profiles can be recomputed
    without a new search."""
    built: dict[str, Fact[Any] | None] = {}
    for fld in fields(SiteFeatures):
        raw = stored.get(fld.name)
        if raw is None:
            built[fld.name] = None
            continue
        value = ZoningKind(raw["value"]) if fld.name == "zoning" else raw["value"]
        as_of = datetime.fromisoformat(raw["as_of"]) if raw.get("as_of") else None
        built[fld.name] = Fact(value, raw["source_id"], as_of, Confidence(raw["confidence"]))
    return SiteFeatures(**built)


def profile_verdicts(
    f: SiteFeatures,
    cfg: ProfilesConfig,
    flags: Sequence[Reason] = (),
    stations: StationDistances | None = None,
) -> dict[str, ProfileVerdict]:
    """Both investor profiles; the PSE 100+ one too when `stations` is given (a parcel check has none)."""
    names = ("built", "container") + (("pse100",) if stations is not None else ())
    return {name: profile_verdict(f, name, cfg, flags, stations) for name in names}


__all__ = [
    "Category",
    "ProfileSpec",
    "ProfileVerdict",
    "Reason",
    "ToCheck",
    "features_from_detail",
    "penalty_flags",
    "profile_verdict",
    "profile_verdicts",
]
