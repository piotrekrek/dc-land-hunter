"""Private distribution operators (OSDp) in a site's gmina: the fact `osd_private_in_gmina`.

Pure rules, no I/O (the register and licences are read by `sources/ure_osd.py`). A site gets the operators
whose licence area lists the gmina that covers most of the site. Informational only: a licence area says who
runs a local grid, not that it has free capacity, and the area is read from free text, so the fact is
`estimated` unless every operator named comes from the hand-checked list.

Only the name (a company: the legal form is checked when the register is read) and the voltages are kept;
no NIP, REGON or address (brief 9.6).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from shapely import STRtree
from shapely.geometry.base import BaseGeometry

from dclh_pipeline.model.provenance import Confidence
from dclh_pipeline.scoring.types import Fact


@dataclass(frozen=True)
class Operator:
    dkn: str
    name: str
    licence: str
    valid_to: str
    kv: tuple[int, ...]  # voltages named in licence section 1, descending
    high_voltage: bool  # section 1 names "wysokie napięcie" with no number
    teryts: tuple[str, ...]  # PRG gminas of the licence area
    checked: bool  # the area comes from `config/ure_osd_areas.csv`, read against the licence

    @property
    def is_110kv(self) -> bool:
        return self.high_voltage or any(v >= 110 for v in self.kv)

    @property
    def voltage_label(self) -> str:
        shown = [v for v in self.kv if v >= 1]
        if shown:
            return "/".join(str(v) for v in shown) + " kV"
        return "WN" if self.high_voltage else "napięcie nieznane"


@dataclass(frozen=True)
class OsdLayer:
    source_id: str
    as_of: datetime
    gminy: tuple[tuple[str, BaseGeometry], ...]  # (TERYT, polygon in EPSG:2180)
    tree: STRtree
    by_teryt: dict[str, tuple[Operator, ...]]

    @classmethod
    def build(
        cls,
        source_id: str,
        as_of: datetime,
        gminy: Sequence[tuple[str, BaseGeometry]],
        operators: Sequence[Operator],
    ) -> OsdLayer:
        grouped: dict[str, list[Operator]] = defaultdict(list)
        for op in operators:
            for teryt in op.teryts:
                grouped[teryt].append(op)
        # Only gminas with an operator need a polygon; the others are "none found".
        geoms = tuple(gminy)
        tree = STRtree([g for _, g in geoms]) if geoms else STRtree([])
        return cls(source_id, as_of, geoms, tree, {t: tuple(ops) for t, ops in grouped.items()})


def _gmina_of(site: BaseGeometry, layer: OsdLayer) -> str | None:
    """TERYT of the gmina covering most of the site."""
    best: tuple[float, str] | None = None
    for i in layer.tree.query(site, predicate="intersects"):
        teryt, geom = layer.gminy[int(i)]
        overlap = site.intersection(geom).area
        if best is None or overlap > best[0]:
            best = (overlap, teryt)
    return None if best is None else best[1]


def osd_private_facts(site: BaseGeometry, layer: OsdLayer | None) -> dict[str, Fact[Any] | None]:
    """`osd_private_in_gmina` (names with voltages, "" when none) and `osd_private_110kv_in_gmina` (bool).

    Both missing when the layer is not loaded or the site lies in no gmina. The register is a partial source
    (the area is free text), so "" means none found, not none exists.
    """
    missing: dict[str, Fact[Any] | None] = {"osd_private_in_gmina": None, "osd_private_110kv_in_gmina": None}
    if layer is None or not layer.gminy:
        return missing
    teryt = _gmina_of(site, layer)
    if teryt is None:
        return missing
    ops = sorted(layer.by_teryt.get(teryt, ()), key=lambda o: (not o.is_110kv, o.name))
    confidence = Confidence.VERIFIED if ops and all(o.checked for o in ops) else Confidence.ESTIMATED

    def fact(value: Any) -> Fact[Any]:
        return Fact(value=value, source_id=layer.source_id, as_of=layer.as_of, confidence=confidence)

    return {
        "osd_private_in_gmina": fact("; ".join(f"{o.name} ({o.voltage_label})" for o in ops)),
        "osd_private_110kv_in_gmina": fact(any(o.is_110kv for o in ops)),
    }
