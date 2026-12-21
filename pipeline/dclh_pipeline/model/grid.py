"""Grid model: classify substations and derive the distribution operator (brief section 5, step 2)."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from enum import StrEnum

from dclh_pipeline.model.provenance import Confidence

# Voltage thresholds in volts. "MV" means anything below 110 kV that is still a distribution level.
V_110 = 110_000
V_220 = 220_000
V_MV_MIN = 1_000


# Node and way ids are separate OSM id spaces, but substations are keyed by one integer. A way gets this
# offset, so a node `n123` and a way `w123` never collide. Real OSM ids are far below it.
WAY_ID_OFFSET = 1_000_000_000_000
_OSM_REF = re.compile(r"([nw]?)(\d+)")


def osm_ref(osm_id: int) -> str:
    """The OSM-style reference of a substation key: `n123` for a node, `w456` for a way."""
    return f"w{osm_id - WAY_ID_OFFSET}" if osm_id >= WAY_ID_OFFSET else f"n{osm_id}"


def parse_osm_ref(text: str) -> int:
    """`n123`, `w456` or a bare `123` (a node) → the integer key. Raises ValueError for anything else."""
    m = _OSM_REF.fullmatch(text.strip().lower())
    if not m:
        raise ValueError(f"{text!r} is not an OSM reference (use 123, n123 or w123)")
    number = int(m.group(2))
    return number + WAY_ID_OFFSET if m.group(1) == "w" else number


class SubstationClass(StrEnum):
    GPZ_110_SN = "GPZ_110_SN"  # 110 kV plus a medium-voltage level: a "GPZ"
    NODE_220_400 = "NODE_220_400"  # PSE transmission node (220 kV or 400 kV present)
    OTHER = "OTHER"  # known voltages, none of the above (e.g. MV only, or a 110 kV-only switchyard)
    UNKNOWN_VOLTAGE = "UNKNOWN_VOLTAGE"  # no usable voltage tag; kept at low confidence, never dropped


class Dso(StrEnum):
    ENEA = "enea"
    ENERGA = "energa"
    TAURON = "tauron"
    PGE = "pge"
    STOEN = "stoen"  # Warsaw's distribution operator (Stoen Operator)
    PSE = "pse"  # transmission operator, not a DSO, but handy as an operator class


# DSOs are matched by their legal names or by the bare short name, because that is what OSM mappers write:
# on the Poland extract (12.10.2026) 510 GPZs say just "Tauron", 203 "Energa" and 72 "Enea". Generation,
# mining and heating subsidiaries (Enea Wytwarzanie, Tauron Ekoenergia, PGE GiEK) own powered brownfields and
# must stay "foreign", so a name that merely starts with a group name does not match.
_OPERATOR_PATTERNS: tuple[tuple[re.Pattern[str], Dso], ...] = (
    (re.compile(r"\benea[\s-]+operator\b|^\s*enea\s*$", re.I), Dso.ENEA),
    (re.compile(r"\benerga[\s-]+operator\b|^\s*energa\s*$", re.I), Dso.ENERGA),
    (re.compile(r"\btauron[\s-]+dystrybucja\b|^\s*tauron\s*$", re.I), Dso.TAURON),
    (re.compile(r"\bpge[\s-]+dystrybucja\b|^\s*pge\s*$", re.I), Dso.PGE),
    (re.compile(r"\bstoen\b", re.I), Dso.STOEN),
    (re.compile(r"\bpse\b|polskie sieci elektroenergetyczne", re.I), Dso.PSE),
)


# Low-voltage levels that mappers write as bare numbers of volts. "400" is the usual 400 V transformer side
# ("15000;400"), not 400 kV. A lone "400" is ambiguous; it is read as volts, because 400 kV stations are
# normally tagged "400000" and a lone "400" is far more often a low-voltage station.
_LV_VOLTS = frozenset({230, 400, 600, 660, 690, 800})


def parse_voltages(tag: str | None) -> list[int]:
    """Parse an OSM `voltage` tag ("110000;15000", "400000", "110 kV") into volts, descending.

    OSM defines the value in volts. A bare number below 1000 is read as kV ("110", "110;15") only when
    nothing says otherwise: it is volts when it is a known low-voltage level (230, 400, 600, 660, 690, 800)
    or when the tag also holds a value of 1000 V or more ("15000;400", "20000;500"). On the Poland extract
    (12.10.2026) 16,426 stations carried tags like "15000;400" (a 15 kV station with a 400 V side); reading
    the 400 as kV made them look like 220/400 kV nodes, of which there are about a hundred.
    Unparsable parts are ignored; an empty list means "no usable voltage".
    """
    if not tag:
        return []
    parsed: list[tuple[float, str | None]] = []
    for part in re.split(r"[;,/]", tag):
        part = part.strip().lower().replace(" ", "")
        m = re.fullmatch(r"(\d+(?:\.\d+)?)(kv|v)?", part)
        if m:
            parsed.append((float(m.group(1)), m.group(2)))
    has_high_volts = any(unit != "kv" and value >= 1000 for value, unit in parsed)
    volts: list[int] = []
    for value, unit in parsed:
        if unit == "kv":
            value *= 1000
        elif unit is None and value < 1000 and not has_high_volts and round(value) not in _LV_VOLTS:
            value *= 1000  # a bare kV value ("110")
        volts.append(round(value))
    return sorted(set(volts), reverse=True)


@dataclass(frozen=True)
class Classification:
    cls: SubstationClass
    voltages: tuple[int, ...]
    confidence: Confidence
    reason: str


def classify_substation(voltage_tag: str | None) -> Classification:
    volts = parse_voltages(voltage_tag)
    if not volts:
        return Classification(
            SubstationClass.UNKNOWN_VOLTAGE, (), Confidence.MISSING, "brak lub nieczytelny tag voltage"
        )
    top = volts[0]
    has_110 = any(V_110 <= v < V_220 for v in volts)
    has_mv = any(V_MV_MIN <= v < V_110 for v in volts)
    if top >= V_220:
        return Classification(
            SubstationClass.NODE_220_400, tuple(volts), Confidence.ESTIMATED, "napięcie ≥ 220 kV"
        )
    if has_110 and has_mv:
        return Classification(SubstationClass.GPZ_110_SN, tuple(volts), Confidence.ESTIMATED, "110 kV + SN")
    if has_110:
        return Classification(
            SubstationClass.OTHER, tuple(volts), Confidence.ESTIMATED, "tylko 110 kV (bez poziomu SN w tagu)"
        )
    return Classification(
        SubstationClass.OTHER, tuple(volts), Confidence.ESTIMATED, "napięcie poniżej 110 kV"
    )


def derive_operator(operator_tag: str | None) -> Dso | None:
    """Map the free-text `operator` tag to a known operator, or None (e.g. an industrial owner)."""
    if not operator_tag:
        return None
    for pattern, dso in _OPERATOR_PATTERNS:
        if pattern.search(operator_tag):
            return dso
    return None


# Rail traction substations (PGE Energetyka Kolejowa, PKP Energetyka) are not an industrial owner's plant, so
# they never make a "powered brownfield" (owner's decision pending; see docs/STATUS.md, 21.10.2026).
_RAIL_TRACTION_PATTERN = re.compile(r"energetyka\s+kolejowa|\bpkp\b", re.I)


def is_foreign_operator(operator_tag: str | None) -> bool:
    """True when an operator is named but is neither a DSO, PSE nor a rail traction operator: a candidate
    "powered brownfield"."""
    if not (operator_tag and operator_tag.strip()):
        return False
    return derive_operator(operator_tag) is None and not _RAIL_TRACTION_PATTERN.search(operator_tag)


# Operators whose own 110 kV station feeds a working utility or network, not a plant that might close:
# waterworks, the oil pipeline, ports, gas transmission and the private distribution operator ESV.
_NOT_A_PLANT_PATTERN = re.compile(
    r"wodoci|\bp?wik\b|mpwik|opolwap|\bpern\b|\bport\b|gaz-system|\besv\b", re.I
)


def is_plant_operator(operator_tag: str | None) -> bool:
    """True when the operator is a plant owner, the only kind of station that makes a "powered brownfield".

    A foreign operator (`is_foreign_operator`) that is not a utility or network (`_NOT_A_PLANT_PATTERN`), and
    whose tag names no DSO or PSE in any of its `;`-separated values ("Wodociągi Toruńskie;Energa").
    """
    if not is_foreign_operator(operator_tag) or _NOT_A_PLANT_PATTERN.search(operator_tag or ""):
        return False
    return all(derive_operator(part) is None for part in (operator_tag or "").split(";"))


class StationClass(StrEnum):
    """Who a 110 kV station serves. Only an operator station is a connection point for a new load."""

    OPERATOR_GPZ = "operator_gpz"  # a DSO or PSE station
    GENERATOR = (
        "generator"  # a wind/PV/plant collector station ("GPO …"): feeds power in, not a connection point
    )
    CUSTOMER = "customer"  # a customer's own station (factory, mine, rail): not offered to a new load
    UNKNOWN = "unknown"  # no tag or name says whose it is


class ClassSource(StrEnum):
    OSM_OPERATOR_TAG = "osm_operator_tag"
    OSM_SUBSTATION_TAG = "osm_substation_tag"
    NAME_PATTERN = "name_pattern"
    OPERATOR_LIST = "operator_list"  # matched to a DSO capacity list (model/gpz_match.py)
    MANUAL = "manual"  # the owner's hand-kept file (data/manual/station_class.csv)


@dataclass(frozen=True)
class StationClassification:
    station_class: StationClass
    source: ClassSource | None  # None when nothing decided it (unknown)
    confidence: Confidence


# OSM `substation=*` values that say a station is not the operator's. Other values (transmission,
# distribution, minor_distribution, traction …) say nothing about the owner.
_SUBSTATION_TAG_CLASS = {
    "generation": StationClass.GENERATOR,
    "industrial": StationClass.CUSTOMER,
}

# Matched on the folded (lowercase, no diacritics) name. "GPO" is a "główny punkt odbioru" of a farm; the
# others name the generator itself. "Odbiorcza" marks a customer's receiving station.
_GENERATOR_NAME = re.compile(r"\b(gpo|farma|farmy|fw|pv|fotowoltaik\w*|elektrowni\w*|wiatrow\w*)\b")
_CUSTOMER_NAME = re.compile(r"\bstacj\w*\s+odbiorcz\w*|\bodbiorcz\w*")


def _fold(text: str) -> str:
    folded = unicodedata.normalize("NFKD", text.replace("ł", "l").replace("Ł", "L"))
    return "".join(c for c in folded if not unicodedata.combining(c)).lower()


def classify_station(
    operator: str | None,
    owner: str | None = None,
    name: str | None = None,
    substation: str | None = None,
) -> StationClassification:
    """Decide from OSM tags whether a station is a DSO/PSE connection point. Pure; first rule that fires wins.

    1. `substation=generation|industrial`: not the operator's (the mapper said so).
    2. `operator` (else `owner`) is a DSO or PSE: an operator GPZ. Estimated: a tag is a claim, not a list.
    3. The name says it is a collector or customer station (GPO, farma, FW, PV, elektrownia, odbiorcza).
    4. `operator`/`owner` names someone else (not a rail traction operator): a customer station.
    5. Otherwise unknown: no evidence either way.
    """
    kind = _SUBSTATION_TAG_CLASS.get((substation or "").strip().lower())
    if kind is not None:
        return StationClassification(kind, ClassSource.OSM_SUBSTATION_TAG, Confidence.ESTIMATED)
    owners = [t for t in (operator, owner) if t and t.strip()]
    if any(derive_operator(t) is not None for t in owners):
        return StationClassification(
            StationClass.OPERATOR_GPZ, ClassSource.OSM_OPERATOR_TAG, Confidence.ESTIMATED
        )
    folded = _fold(name or "")
    if _GENERATOR_NAME.search(folded):
        return StationClassification(StationClass.GENERATOR, ClassSource.NAME_PATTERN, Confidence.ESTIMATED)
    if _CUSTOMER_NAME.search(folded):
        return StationClassification(StationClass.CUSTOMER, ClassSource.NAME_PATTERN, Confidence.ESTIMATED)
    if any(is_foreign_operator(t) for t in owners):
        return StationClassification(
            StationClass.CUSTOMER, ClassSource.OSM_OPERATOR_TAG, Confidence.ESTIMATED
        )
    return StationClassification(StationClass.UNKNOWN, None, Confidence.MISSING)


OPERATOR_LIST_MATCH = StationClassification(
    StationClass.OPERATOR_GPZ, ClassSource.OPERATOR_LIST, Confidence.VERIFIED
)
