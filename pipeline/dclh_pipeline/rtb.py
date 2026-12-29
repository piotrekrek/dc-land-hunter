"""RTB evidence: a proposed status per workstream, from the stored site facts and the manual power evidence.

A pure function of the site's `detail` JSON (`score.items`, `score.exclusions`, `features`), the evidence
the team typed in and the thresholds in `config/scoring.yaml` (`rtb:`). It only proposes: the team decides.
Every reason names the fact and carries its source and date, so the export can link each statement to it.

Rules that hold whatever the data says:
- environment is never green with a deposit overlap, and red when a hard environmental exclusion fired;
- power is never better than yellow below `conditions_issued` (rumour, informal opinion, application filed);
- planning is green only with an MPZP in force that allows production;
- concept and commercial are the team's judgement: yellow unless data clearly rules the site out.

The power workstream also lists the grid expert's checks (meeting 07.12.2026) as fixed "do weryfikacji"
lines, names a large PV farm nearby and gives the tier backup distances. None of them changes the status:
public data cannot answer them.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any, Literal

from dclh_pipeline.config import ScoringConfig

Status = Literal["green", "yellow", "red"]

EVIDENCE_LEVELS: tuple[str, ...] = (
    "rumour",
    "informal_opinion",
    "application_filed",
    "conditions_issued",
    "agreement_signed",
)
EVIDENCE_LABEL_PL: dict[str, str] = {
    "rumour": "Plotka",
    "informal_opinion": "Nieformalna opinia operatora",
    "application_filed": "Wniosek złożony (opłata i zaliczka)",
    "conditions_issued": "Warunki wydane",
    "agreement_signed": "Umowa podpisana",
}
# From this level up the operator has put the power in writing, so power may be green.
_DOCUMENTED_FROM = EVIDENCE_LEVELS.index("conditions_issued")
POWER_EVIDENCE_SOURCE = "power_evidence"

# The grid expert's checks of a connection point (07.12.2026): no public data answers them, so no status.
POWER_CHECKLIST_PL: tuple[str, ...] = (
    "Do weryfikacji: czy najbliższa stacja PSE ma zasilanie dwustronne i czy da się dostać osobne pole "
    "(pełna rezerwa).",
    "Do weryfikacji: czy na terenie stacji jest miejsce na nowe pole.",
    "Do weryfikacji: trasa kabla ze stacji do terenu (zabudowa, Natura 2000, ograniczenia środowiskowe).",
    "Do weryfikacji: układ GPZ (H4/H6, sprzęgło sekcji), czyli czy GPZ ma rezerwę zasilania.",
)

# A PV farm of 50 MW or more this close is named in the power notes; a farther one gets only its distance.
PV_FARM_NOTE_KM = 20.0

_RANK = {"green": 0, "yellow": 1, "red": 2}
TEAM_JUDGEMENT_PL = "do oceny przez zespół"

# Hard-filter key -> feature that decided it. Only these filters decide the environment workstream.
_ENV_EXCLUSIONS: dict[str, str] = {
    "protected_nature_pct_over": "protected_nature_pct",
    "flood_10_or_1_pct": "flood_10_or_1_pct",
    "mining_area_active": "mining_area_pct",
    "forest_pct_over": "forest_pct",
    "soil_class_I_II_pct_over": "soil_class_i_ii_pct",
    "heritage_register": "on_heritage_register",
}
# Constraints that must be known before the environment can be green: (feature, name).
_ENV_REQUIRED: tuple[tuple[str, str], ...] = (
    ("protected_nature_pct", "Natura 2000 i obszary chronione"),
    ("flood_10_or_1_pct", "strefa zalewowa 10% / 1%"),
    ("forest_pct", "las"),
    ("deposit_overlap_pct", "złoża kopalin"),
    ("mining_area_pct", "obszary górnicze"),
)
# Flags that only lower the environment to yellow: (feature, name).
_ENV_FLAGS: tuple[tuple[str, str], ...] = (
    ("landscape_park_or_ochk", "park krajobrazowy lub OChK"),
    ("gas_pipeline_zone", "strefa gazociągu"),
    ("airport_ols", "powierzchnie ograniczające lotniska"),
)

_PATH_PL = {
    "mpzp_in_force": "MPZP obowiązuje",
    "mpzp_or_zpi": "potrzebny MPZP lub ZPI",
    "wz_possible": "WZ możliwa",
}
_OUZ_PL = {"yes": "w OUZ", "no": "poza OUZ", "partial": "częściowo w OUZ"}
_ZONING_PL = {
    "mpzp_production": "MPZP z przeznaczeniem produkcyjno-usługowym",
    "plan_ogolny_SG": "plan ogólny: strefa gospodarcza",
    "procedure_in_progress": "procedura planistyczna w toku",
    "unknown": "brak planu w rejestrze",
    "other": "przeznaczenie nie dopuszcza produkcji",
}


@dataclass(frozen=True)
class PowerEvidence:
    """The manual power evidence of one site (table `power_evidence`); no row means `rumour`."""

    level: str = "rumour"
    document_date: date | None = None
    conditions_expiry: date | None = None
    attachment_url: str | None = None


@dataclass(frozen=True)
class Reason:
    text_pl: str
    source_id: str | None
    as_of: str | None  # ISO date or datetime of the fact the reason rests on


@dataclass(frozen=True)
class Workstream:
    key: str
    label_pl: str
    status: Status
    reasons: tuple[Reason, ...] = field(default_factory=tuple)


def _n(value: float, digits: int = 1) -> str:
    """A number with a decimal comma and no trailing zeros: 0,5; 63; 2,4."""
    text = f"{value:.{digits}f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text.replace(".", ",")


def _fmt_date(value: date) -> str:
    return value.strftime("%d.%m.%Y")


class _Builder:
    """Collects reasons; the status is the worst one said, starting from green."""

    def __init__(self, features: Mapping[str, Any]) -> None:
        self.features = features
        self.status: Status = "green"
        self.reasons: list[Reason] = []

    def fact(self, key: str) -> Mapping[str, Any] | None:
        found = self.features.get(key)
        return found if isinstance(found, Mapping) else None

    def value(self, key: str) -> Any:
        found = self.fact(key)
        return None if found is None else found.get("value")

    def number(self, key: str) -> float | None:
        value = self.value(key)
        return float(value) if isinstance(value, int | float) and not isinstance(value, bool) else None

    def as_of(self, key: str) -> str | None:
        found = self.fact(key)
        return None if found is None else found.get("as_of")

    def say(self, status: Status | None, text: str, key: str) -> None:
        """A reason resting on feature `key` (its source and date); `status` raises it, None only notes."""
        fact = self.fact(key)
        self._add(status, text, fact.get("source_id") if fact else None, fact.get("as_of") if fact else None)

    def say_from(
        self, status: Status | None, text: str, source: str | None, as_of: str | None = None
    ) -> None:
        """A reason with an explicit source (a missing fact, a rule, the manual evidence)."""
        self._add(status, text, source, as_of)

    def _add(self, status: Status | None, text: str, source: str | None, as_of: str | None) -> None:
        self.reasons.append(Reason(text, source, as_of))
        if status is not None and _RANK[status] > _RANK[self.status]:
            self.status = status

    def done(self, key: str, label: str) -> Workstream:
        return Workstream(key, label, self.status, tuple(self.reasons))


def _land(f: _Builder, cfg: ScoringConfig) -> Workstream:
    ha_min = _n(cfg.target.ha_min, 0)
    area = f.number("area_ha")
    if area is None:
        f.say_from("yellow", "Brak danych o powierzchni terenu.", "egib")
    elif area < cfg.target.ha_min:
        f.say("red", f"Powierzchnia {_n(area)} ha jest poniżej minimum {ha_min} ha.", "area_ha")
    else:
        f.say(None, f"Powierzchnia {_n(area)} ha (minimum {ha_min} ha).", "area_ha")
    compactness = f.number("compactness")
    if compactness is None:
        f.say_from("yellow", "Brak danych o zwartości kształtu terenu.", "egib")
    elif compactness < cfg.land.compactness_min:
        low = _n(cfg.land.compactness_min, 2)
        f.say(
            "yellow",
            f"Zwartość kształtu {_n(compactness, 2)} poniżej {low}: trudniej zabudować.",
            "compactness",
        )
    else:
        f.say(None, f"Zwartość kształtu {_n(compactness, 2)}.", "compactness")
    parcels = f.number("parcel_count")
    if parcels is None:
        f.say_from("yellow", "Brak danych o liczbie działek ewidencyjnych.", "egib")
    elif parcels > cfg.rtb.parcels_yellow_over or parcels > cfg.land.parcels_zero:
        high = parcels > cfg.land.parcels_zero
        limit = cfg.land.parcels_zero if high else cfg.rtb.parcels_yellow_over
        text = (
            f"{_n(parcels, 0)} działek (powyżej {limit}). Liczba właścicieli nieustalona. "
            "Sprawdź możliwość wspólnego zakupu."
        )
        f.say("red" if high else "yellow", text, "parcel_count")
    else:
        f.say(None, f"{_n(parcels, 0)} działek ewidencyjnych.", "parcel_count")
    return f.done("land", "Grunt")


def _distance_note(f: _Builder, key: str, name: str, limit_km: float, near: bool) -> None:
    km = f.number(key)
    if km is None:
        f.say_from(None, f"Brak danych: {name}.", "osm_power")
        return
    verdict = "w granicy akceptowalnej" if near else "za daleko"
    f.say(
        None, f"{name}: {_n(km)} km (akceptowalnie do {_n(limit_km, 0)} km), {verdict}; szacunek z OSM.", key
    )


def _grid_distances(f: _Builder, cfg: ScoringConfig) -> None:
    """Notes on the 110 kV distances; red when both are known and beyond the acceptable distance."""
    line, gpz = f.number("dist_line110_km"), f.number("dist_gpz110_km")
    near_line = line is not None and line <= cfg.rtb.line110_acceptable_km
    near_gpz = gpz is not None and gpz <= cfg.rtb.gpz110_acceptable_km
    _distance_note(f, "dist_line110_km", "Najbliższa linia 110 kV", cfg.rtb.line110_acceptable_km, near_line)
    _distance_note(f, "dist_gpz110_km", "Najbliższy GPZ 110/SN", cfg.rtb.gpz110_acceptable_km, near_gpz)
    if near_line or near_gpz:
        return
    when = f.as_of("dist_line110_km")
    if line is not None and gpz is not None:
        f.say_from("red", "Brak linii ani GPZ 110 kV w akceptowalnej odległości.", "osm_power", when)
    else:
        f.say_from("yellow", "Odległość do sieci 110 kV nieznana: brak danych.", "osm_power", when)


def _pv_farm(f: _Builder) -> None:
    """The nearest PV farm of 50 MW or more (B5.1): a note only, never a status."""
    km = f.number("dist_pv_farm_50mw_km")
    if km is None:
        f.say_from(None, "Farma PV ≥ 50 MW: brak danych w OSM.", "osm_power")
        return
    limit = PV_FARM_NOTE_KM
    if km > limit:
        text = f"Najbliższa farma PV ≥ 50 MW: {_n(km)} km (dalej niż {_n(limit, 0)} km); szacunek z OSM."
        f.say(None, text, "dist_pv_farm_50mw_km")
        return
    name = f.value("pv_farm_50mw_name")
    mw = f.number("pv_farm_50mw_mw")
    what = f"Farma PV „{name}”" if name else "Farma PV"
    size = f" ({_n(mw, 0)} MW)" if mw is not None else ""
    f.say(
        None,
        f"{what}{size} w odległości {_n(km)} km; szacunek z OSM. Stacja z wieloma przyłączonymi źródłami "
        "zwykle chętnie przyjmie duży odbiór: zapytaj operatora. PV nie zastąpi zasilania z sieci.",
        "dist_pv_farm_50mw_km",
    )


def _choczewo(f: _Builder, km: float | None) -> None:
    """B5.3: a site of Pomorskie near the new Choczewo 400 kV station; a note only, never a status."""
    if km is None:
        return
    text = (
        f"Rejon Choczewa: nowa stacja 400 kV PSE ({_n(km, 0)} km od lokalizacji), kolejka odbiorców w ODB; "
        "szacunek z OSM, do weryfikacji w PSE."
    )
    f.say_from(None, text, "osm_power")


_CROSSINGS_PL = (
    ("rail", "linię kolejową"),
    ("motorway", "autostradę"),
    ("river", "rzekę"),
)


def _quoted(name: str) -> str:
    """An OSM station name in Polish quotes; one that already has them ("… „GPZ Kowary”") is left as it is."""
    return name if "„" in name else f"„{name}”"


def _share_pl(value: float) -> str:
    return "<1" if 0 < value < 1 else _n(value, 0)


def _route_line(entry: Mapping[str, Any], target: str, corridor_m: float) -> str:
    """One sentence about the straight cable route to a GPZ or a PSE node (C5)."""
    km = entry.get("km")
    length = f"{_n(float(km))} km" if isinstance(km, int | float) else "odległość nieznana"
    head = f"Trasa kabla do {target} ({length} w linii prostej)"
    if not entry.get("measured"):
        return f"{head}: za długa, by ocenić korytarz."
    parts: list[str] = []
    for key, name in (
        ("built_up_pct", "zabudowy"),
        ("protected_pct", "obszarów chronionych"),
        ("forest_pct", "lasu"),
    ):
        share = entry.get(key)
        if isinstance(share, int | float):
            parts.append(f"{_share_pl(float(share))}% {name}")
    crossed: list[str] = []
    for key, name in _CROSSINGS_PL:
        count = entry.get(key)
        if isinstance(count, int) and count > 0:
            crossed.append(name if count == 1 else f"{name} ({count}×)")
    if crossed:
        parts.append("przecina " + ", ".join(crossed))
    elif all(isinstance(entry.get(k), int) for k, _ in _CROSSINGS_PL):
        parts.append("bez przecięć kolei, autostrad i rzek")
    corridor = f"w korytarzu {_n(corridor_m, 0)} m"
    covered = entry.get("covered_pct")
    if isinstance(covered, int | float) and covered < 99.95:
        # BDOT10k covers the powiat of the site only; the built-up and forest shares rest on that part.
        corridor += f" (zabudowa i las: dane dla {_n(float(covered), 0)}% korytarza, w powiecie lokalizacji)"
    return f"{head}, {corridor}: " + "; ".join(parts) + "." if parts else f"{head}: brak danych o korytarzu."


def _route_corridor(f: _Builder) -> None:
    """The cable route proxy (C5): a note only, never a status. The straight line is not the real route."""
    value = f.value("route_corridor")
    if not isinstance(value, Mapping):
        f.say_from(
            None,
            "Trasa kabla do GPZ i węzła PSE: brak danych (liczona przy wyszukiwaniu i backfillu).",
            "osm_power",
        )
        return
    corridor = float(value.get("corridor_m") or 0)
    for key, target in (("gpz", "GPZ"), ("node", "węzła PSE 220/400 kV")):
        entry = value.get(key)
        if not isinstance(entry, Mapping):
            continue
        name = entry.get("name") if key == "gpz" else None
        what = f"{target} {_quoted(str(name))}" if name else target
        f.say(None, _route_line(entry, what, corridor) + " Szacunek z BDOT10k, OSM i GDOŚ.", "route_corridor")


def _osd_private(f: _Builder) -> None:
    """Private distribution operators in the gmina (B5.2): a note only, never a status."""
    names = f.value("osd_private_in_gmina")
    if not isinstance(names, str) or not names:
        return
    text = (
        f"Prywatny operator sieci dystrybucyjnej w gminie (rejestr URE): {names}. "
        "To drugi możliwy podmiot do pytania o przyłączenie, ale obszar koncesji nie mówi o wolnej mocy."
    )
    if f.value("osd_private_110kv_in_gmina") is True:
        text += " Sieć 110 kV tego operatora"
        text += (
            " razem z terenem przemysłowym z własną stacją wzmacnia ślad istniejącego przyłącza."
            if f.value("powered_brownfield") is True
            else " może być punktem przyłączenia obok sieci OSD."
        )
    f.say(None, text, "osd_private_in_gmina")


def tier_backup_pl(node2_km: float | None, second_gpz_km: float | None) -> str:
    """The tier backup line (D5): a feed from a second source, as distances only. Informational, no points.

    `node2_km` is the second independent PSE 220/400 kV station (`sites.node2_km`, E5); `second_gpz_km` the
    second operator GPZ (`dist_second_gpz_km`, B2). A missing value names what fills it.
    """
    pse = (
        f"druga niezależna stacja PSE {_n(node2_km)} km"
        if node2_km is not None
        else "druga niezależna stacja PSE: brak danych (uzupełnia `dclh backfill-node-id --write` albo "
        "kolejne wyszukiwanie w powiecie)"
    )
    gpz = (
        f"druga stacja operatora {_n(second_gpz_km)} km"
        if second_gpz_km is not None
        else "druga stacja operatora: brak danych (uzupełni je kolejne wyszukiwanie w powiecie)"
    )
    return f"Rezerwa z innego źródła (tier): {pse} / {gpz}; odległości z OSM, szacunek; do weryfikacji."


def _tier_backup(f: _Builder, node2_km: float | None) -> None:
    fact = f.fact("dist_second_gpz_km")
    text = tier_backup_pl(node2_km, f.number("dist_second_gpz_km"))
    source = fact.get("source_id") if fact else "osm_power"
    f.say_from(None, text, source, fact.get("as_of") if fact else None)


def _second_phase(f: _Builder, cfg: ScoringConfig, project_mw: float | None, spare_ha: float | None) -> None:
    """ "Druga faza z PSE" (R1): spare land is room for a second phase, not power; a note, not a status."""
    large = cfg.target.large_campus_mw
    node = f.number("dist_node_220_400_km")
    where = (
        f"najbliższy węzeł 220/400 kV: {_n(node)} km (OSM, szacunek)"
        if node is not None
        else ("najbliższy węzeł 220/400 kV: brak danych")
    )
    when = f.as_of("dist_node_220_400_km")
    if project_mw is not None and project_mw > large:
        text = f"Druga faza z PSE: wniosek od razu do PSE; {where}."
    elif spare_ha is not None and spare_ha > 0:
        text = (
            f"Druga faza z PSE: zapas terenu {_n(spare_ha)} ha to miejsce na drugą fazę, nie moc. "
            f"Powyżej ok. {_n(large, 0)} MW potrzebne osobne przyłączenie do PSE i własna stacja; {where}."
        )
    else:
        return
    f.say_from(None, text, "osm_power", when)


def _power(
    f: _Builder,
    cfg: ScoringConfig,
    evidence: PowerEvidence,
    project_mw: float | None,
    spare_ha: float | None,
    today: date,
    node2_km: float | None = None,
    choczewo_km: float | None = None,
) -> Workstream:
    _grid_distances(f, cfg)
    _tier_backup(f, node2_km)
    _pv_farm(f)
    _choczewo(f, choczewo_km)
    _route_corridor(f)
    _osd_private(f)
    _second_phase(f, cfg, project_mw, spare_ha)
    label = EVIDENCE_LABEL_PL.get(evidence.level, evidence.level)
    when = evidence.document_date.isoformat() if evidence.document_date else None
    f.say_from(None, f"Dowód mocy: {label}.", POWER_EVIDENCE_SOURCE, when)
    if EVIDENCE_LEVELS.index(evidence.level) < _DOCUMENTED_FROM:
        text = "Bez wydanych warunków przyłączenia moc nie może być lepsza niż żółta."
        f.say_from("yellow", text, POWER_EVIDENCE_SOURCE, when)
    elif evidence.conditions_expiry is not None and evidence.conditions_expiry < today:
        text = f"Warunki przyłączenia wygasły {_fmt_date(evidence.conditions_expiry)}."
        f.say_from("yellow", text, POWER_EVIDENCE_SOURCE, when)
    if project_mw is not None and project_mw > cfg.target.large_campus_mw:
        node = f.number("dist_node_220_400_km")
        if node is None or node > cfg.rtb.node_220_400_km:
            km = _n(cfg.rtb.node_220_400_km, 0)
            text = f"Projekt {_n(project_mw, 0)} MW wymaga węzła 220/400 kV w promieniu {km} km."
            f.say_from("yellow", text, "osm_power", f.as_of("dist_node_220_400_km"))
    for line in POWER_CHECKLIST_PL:
        f.say_from(None, line, None)
    f.say_from(
        None, "Odległości do sieci to wskaźnik zastępczy, nie potwierdzona dostępność mocy.", "osm_power"
    )
    return f.done("power", "Moc")


def _planning(f: _Builder) -> Workstream:
    path, zoning, in_ouz = f.value("planning_path"), f.value("zoning"), f.value("in_ouz")
    if zoning is not None:
        f.say(None, f"Przeznaczenie: {_ZONING_PL.get(str(zoning), str(zoning))}.", "zoning")
    if path is not None:
        ouz = _OUZ_PL.get(str(in_ouz), "OUZ nieznany")
        f.say(None, f"Ścieżka planistyczna: {_PATH_PL.get(str(path), str(path))} ({ouz}).", "planning_path")
    if zoning == "other":
        f.say("red", "Przeznaczenie terenu wyklucza zabudowę produkcyjną.", "zoning")
    elif path == "mpzp_in_force" and zoning == "mpzp_production":
        f.say("green", "MPZP obowiązuje i dopuszcza produkcję.", "planning_path")
    elif zoning is None and path is None:
        text = (
            "Brak danych planistycznych: brak planu w Rejestrze Urbanistycznym oznacza „nieznane”, nie „złe”."
        )
        f.say_from("yellow", text, "ru")
    else:
        text = "Brak obowiązującego MPZP z przeznaczeniem produkcyjnym: potrzebny plan, ZPI albo decyzja WZ."
        f.say("yellow", text, "planning_path" if path is not None else "zoning")
    return f.done("planning", "Planowanie")


def _deposit_names(f: _Builder) -> str:
    listed = f.value("deposit_list")
    names: list[str] = []
    if isinstance(listed, Sequence) and not isinstance(listed, str):
        for d in listed:
            if isinstance(d, Mapping) and d.get("name"):
                mineral = str(d.get("mineral") or "").lower()
                names.append(f"{d['name']} ({mineral})" if mineral else str(d["name"]))
    return ", ".join(names)


def _environment(f: _Builder, cfg: ScoringConfig, exclusions: Sequence[Mapping[str, Any]]) -> Workstream:
    for ex in exclusions:
        feature = _ENV_EXCLUSIONS.get(str(ex.get("key")))
        if feature is not None:
            f.say("red" if ex.get("mode") == "exclude" else "yellow", str(ex.get("reason_pl")), feature)
    overlap = f.number("deposit_overlap_pct")
    if overlap is not None and overlap > 0:
        names = _deposit_names(f)
        what = f"Złoże „{names}”" if names else "Udokumentowane złoże kopaliny"
        text = f"{what} pod {_n(overlap, 0)}% terenu: środowisko nie może być zielone (MIDAS)."
        f.say("yellow", text, "deposit_overlap_pct")
    over: tuple[tuple[str, float, str], ...] = (
        ("flood_0_2_pct", 0.0, "Strefa zalewowa 0,2%"),
        ("mining_terrain_pct", 0.0, "Teren górniczy"),
        ("forest_pct", cfg.rtb.forest_yellow_pct, "Las"),
        ("soil_class_iii_pct", cfg.rtb.soil_iii_yellow_pct, "Gleby klasy III"),
    )
    for key, limit, name in over:
        pct = f.number(key)
        if pct is not None and pct > limit:
            f.say("yellow", f"{name}: {_n(pct, 0)}% terenu (próg {_n(limit, 0)}%).", key)
    for key, name in _ENV_FLAGS:
        if f.value(key) is True:
            f.say("yellow", f"Teren w obszarze: {name}.", key)
    for key, name in _ENV_REQUIRED:
        number = f.number(key)
        if number is None:
            f.say_from("yellow", f"Brak danych: {name}.", None)
        elif number == 0:
            f.say(None, f"{name.capitalize()}: brak nakładania.", key)
    if f.value("env_decision_found") is None:
        f.say_from(None, "Decyzja środowiskowa: brak danych, do sprawdzenia w urzędzie.", None)
    return f.done("environment", "Środowisko")


def _concept(
    f: _Builder, cfg: ScoringConfig, exclusions: Sequence[Mapping[str, Any]], split: bool
) -> Workstream:
    area = f.number("area_ha")
    for ex in exclusions:
        if ex.get("key") == "residential_within_m" and ex.get("mode") == "exclude":
            f.say("red", str(ex.get("reason_pl")), "residential_min_m")
    near = f.number("residential_min_m")
    if near is not None and near < cfg.rtb.residential_yellow_m:
        text = f"Najbliższa zabudowa mieszkaniowa: {_n(near, 0)} m (BDOT10k): ryzyko sprzeciwu mieszkańców."
        f.say(None, text, "residential_min_m")
    if area is not None and area < cfg.target.ha_min:
        text = f"Teren {_n(area)} ha nie mieści koncepcji (minimum {_n(cfg.target.ha_min, 0)} ha)."
        f.say("red", text, "area_ha")
    elif split and area is not None:
        lo, hi = cfg.target.ha_ideal
        f.say(None, f"Teren {_n(area)} ha: rozważ podział na działkę {_n(lo, 0)}–{_n(hi, 0)} ha.", "area_ha")
    f.say_from("yellow", f"Układ, chłodzenie i odzysk ciepła: {TEAM_JUDGEMENT_PL}.", None)
    return f.done("concept", "Koncepcja")


def _commercial(f: _Builder) -> Workstream:
    if f.value("public_seller") is True:
        f.say(None, "Sprzedający jest podmiotem publicznym.", "public_seller")
    f.say_from("yellow", f"Cena, sprzedający i model transakcji: {TEAM_JUDGEMENT_PL}.", None)
    return f.done("commercial", "Handel")


def propose_rag(
    detail: Mapping[str, Any],
    evidence: PowerEvidence,
    cfg: ScoringConfig,
    *,
    today: date | None = None,
    node2_km: float | None = None,
    choczewo_km: float | None = None,
) -> list[Workstream]:
    """Six workstreams with a proposed status and reasons, from a site's `detail` JSON.

    `choczewo_km` is the distance to the Choczewo 400 kV station when the site lies in the configured
    voivodeship within `rtb.choczewo_km` of it (the caller checks, see `choczewo_distance_km`), else None."""
    if evidence.level not in EVIDENCE_LEVELS:
        raise ValueError(f"unknown power evidence level: {evidence.level!r}")
    score = detail.get("score") or {}
    features = detail.get("features") or {}
    exclusions: Sequence[Mapping[str, Any]] = score.get("exclusions") or []
    project_mw = score.get("project_mw")
    spare_ha = score.get("spare_ha")
    day = today or datetime.now(UTC).date()

    def new() -> _Builder:
        return _Builder(features)

    return [
        _land(new(), cfg),
        _power(
            new(),
            cfg,
            evidence,
            float(project_mw) if project_mw is not None else None,
            float(spare_ha) if spare_ha is not None else None,
            day,
            node2_km,
            choczewo_km,
        ),
        _planning(new()),
        _environment(new(), cfg, exclusions),
        _concept(new(), cfg, exclusions, bool(score.get("split_suggested"))),
        _commercial(new()),
    ]
