"""Private distribution operators (OSDp): the URE register of electricity system operators plus the licences.

`GET https://api.ure.gov.pl/api/operatorelectricitysystem` lists every electricity distribution operator
(about 200) with the licence decision as a PDF. The register has no area: it is in section
"1. Przedmiot i zakres działalności" of the licence. Most of the operators are factory, port, park or PV-farm
grids; the four big DSOs and PSE are left out here (they are the public network, which other layers cover).
A site inside such an operator's licence area has a second party that can connect it, and a 110 kV operator
is a powered-brownfield signal. It is informational: a licence area says nothing about free capacity.

What is stored. The snapshot is a JSON file with, per operator that has a legal form, the name, the licence
number and end date, the voivodeship of the seat and the text of licence section 1. The NIP, REGON, street
address and every other part of the register row stay out, as does the licence text beyond section 1. Sole
traders and civil partnerships (a person's name) are dropped before anything is saved. `parse()` reads the
saved text, so a better parser can run again without downloading.

Polite use: the register answers at most 25 requests a minute (`X-Rate-Limit-Limit`), so licence PDFs are
fetched one per `PDF_INTERVAL_S` and kept under `data/raw/ure_osd/pdf/` (a licence is a new file with a new
id when it changes, so a cached one is never stale).

Areas: `parse()` reads gminas and powiats from the text and `match_gminas` places them on PRG gminas.
Operators in `config/ure_osd_areas.csv` (checked by hand against the licence) use that list instead. A name
that is ambiguous or not found is left out, never guessed.
"""

from __future__ import annotations

import csv
import json
import logging
import re
import time
from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC
from pathlib import Path
from typing import Any, ClassVar

import pandas as pd

from dclh_pipeline.config import SourceSpec
from dclh_pipeline.http import PoliteClient
from dclh_pipeline.model.osd import Operator, OsdLayer
from dclh_pipeline.settings import get_settings
from dclh_pipeline.snapshots import Snapshot, SnapshotStore
from dclh_pipeline.sources.base import Source

log = logging.getLogger(__name__)

REGISTER_URL = "https://api.ure.gov.pl/api/operatorelectricitysystem"
PDF_INTERVAL_S = 2.6  # 23 requests a minute, under the register's limit of 25
MAX_PDF_FAILURES = 0.2  # more than this share of licences unreadable: the run fails
SECTION_MAX_CHARS = 8000
MIN_OPERATORS = 50  # the register held 198 in December 2026
COLUMNS = ["dkn", "name", "seat_voivodeship", "valid_to", "licence", "section1"]
AREAS_CSV_NAME = "ure_osd_areas.csv"

# The public network: left out. Matched on the lower-case name.
PUBLIC_DSO = re.compile(
    r"enea operator|tauron dystrybucja|pge dystrybucja|energa-operator|energa operator|stoen operator|"
    r"innogy stoen|polskie sieci elektroenergetyczne"
)
# A legal form that marks a company. A name without one may be a person (sole trader, civil partnership).
_LEGAL_FORM = re.compile(
    r"sp\s*\.?\s*z\s*o\s*\.?\s*o|z ograniczon\w+ odpowiedz|(?-i:\bS\.?\s?A\.?)(?=\s|$|,)|spółka akcyjna|"
    r"sp\.\s*(?:k|j|p)\b|spółka (?:komandytowa|jawna|partnerska)|spółdzielnia|przedsiębiorstwo państwowe|"
    r"\bgmina\b|akademia|uniwersytet|politechnika",
    re.IGNORECASE,
)


class UreOsdConnector(Source):
    id: ClassVar[str] = "ure_osd"

    def __init__(
        self,
        spec: SourceSpec,
        *,
        pdf_interval_s: float = PDF_INTERVAL_S,
        sleep: Callable[[float], None] = time.sleep,
        min_operators: int = MIN_OPERATORS,
    ) -> None:
        super().__init__(spec)
        self.pdf_interval_s = pdf_interval_s
        self._sleep = sleep
        self.min_operators = min_operators

    def fetch(self, client: PoliteClient, store: SnapshotStore) -> Snapshot:
        resp = client.get(REGISTER_URL)
        resp.raise_for_status()
        rows = resp.json()
        if not isinstance(rows, list):
            raise ValueError("ure_osd: the register did not return a list")
        operators = select_operators(rows)
        if len(operators) < self.min_operators:
            raise ValueError(
                f"ure_osd: only {len(operators)} operators with a legal form (expected {self.min_operators}+)"
            )
        cache = store.root / self.id / "pdf"
        cache.mkdir(parents=True, exist_ok=True)
        failed = 0
        out: list[dict[str, str]] = []
        for op in operators:
            try:
                section = self._section1(client, op["plik"], cache)
            except Exception as exc:  # one broken licence must not lose the others
                failed += 1
                section = ""
                log.warning("ure_osd: licence %s unreadable: %s: %s", op["dkn"], type(exc).__name__, exc)
            out.append({k: op[k] for k in COLUMNS[:-1]} | {"section1": section})
        if failed > MAX_PDF_FAILURES * len(operators):
            raise ValueError(f"ure_osd: {failed} of {len(operators)} licences unreadable; not saving")
        content = json.dumps({"operators": out}, ensure_ascii=False, sort_keys=True, indent=0).encode()
        return store.save(self.id, content, suffix=".json", url=REGISTER_URL, content_type="application/json")

    def _section1(self, client: PoliteClient, url: str, cache: Path) -> str:
        if not url:
            return ""
        pdf = cache / f"{url.rstrip('/').rsplit('/', 1)[-1]}.pdf"
        if not pdf.exists():
            self._sleep(self.pdf_interval_s)
            tmp = pdf.with_suffix(".part")
            client.download(url, tmp)
            tmp.rename(pdf)
        return licence_section1(pdf)

    def parse(self, snapshot: Snapshot) -> pd.DataFrame:
        doc = json.loads(snapshot.path.read_text(encoding="utf-8"))
        table = pd.DataFrame(doc["operators"], columns=COLUMNS)
        if table.empty:
            raise ValueError("ure_osd: the saved snapshot has no operators")
        return table


def select_operators(rows: Iterable[dict[str, Any]]) -> list[dict[str, str]]:
    """Distribution operators with a legal form, minus the public network, reduced to the kept fields.

    The register's own name, NIP, REGON and address are not carried over except the name (a company's).
    """
    kept: list[dict[str, str]] = []
    for row in rows:
        name = str(row.get("nazwa") or "").strip()
        if row.get("rodzajOperatora") != "OSDe" or not name:
            continue
        if PUBLIC_DSO.search(name.lower()) or not _LEGAL_FORM.search(name):
            continue
        licence = re.search(r"nr\s+(\S+)", str(row.get("obszarDzialaniaOperatora") or ""))
        kept.append(
            {
                "dkn": str(row.get("dkn") or ""),
                "name": re.sub(r"\s+", " ", name.replace('"', "")),
                "seat_voivodeship": str(row.get("wojewodztwo") or "").strip().lower(),
                "valid_to": str(row.get("dataDo") or "")[:10],
                "licence": licence.group(1).rstrip(".,;") if licence else "",
                "plik": str(row.get("plik") or ""),
            }
        )
    return kept


_SECTION_START = re.compile(r"1\.\s*Przedmiot\s+i\s+zakres\s+działalno", re.IGNORECASE)
_SECTION_END = re.compile(r"\n\s*2\.\s*Warunki\s+wykonywania", re.IGNORECASE)


def licence_section1(pdf: Path, max_pages: int = 8) -> str:
    """The text of licence section 1 ("Przedmiot i zakres działalności"), or "" when there is none."""
    import pdfplumber

    with pdfplumber.open(pdf) as doc:
        text = "\n".join((page.extract_text() or "") for page in doc.pages[:max_pages])
    return section1_text(text)


def section1_text(text: str) -> str:
    starts = list(_SECTION_START.finditer(text))
    if not starts:
        return ""
    start = starts[-1].start() if len(starts) > 1 and starts[0].start() < 200 else starts[0].start()
    end = _SECTION_END.search(text, start)
    body = text[start : end.start() if end else start + SECTION_MAX_CHARS]
    return re.sub(r"[ \t]+", " ", body).strip()[:SECTION_MAX_CHARS]


# --------------------------------------------------------------------------- reading the area

_VOLTAGE = re.compile(r"(\d+(?:[.,]\d+)?)\s*kV", re.IGNORECASE)
# "wysokiego napięcia", "wysokich napięć": a high-voltage (110 kV class) network without a number.
_HIGH_VOLTAGE = re.compile(r"wysok\w+\s+napi[ęe]\w+", re.IGNORECASE)
_CAP = r"[A-ZĄĆĘŁŃÓŚŹŻ][\wąćęłńóśźżĄĆĘŁŃÓŚŹŻ\-]*"
_NAME = rf"{_CAP}(?:\s{_CAP})*"
_GMINA_LIST = re.compile(
    rf"(?i:\bgmin\w*[:\s\uf02d\u2212\u2013\u2022-]+(?:miejsko[\s-]+wiejsk\w+\s+|miejsk\w+\s+|wiejsk\w+\s+)?)"
    rf"(?P<names>{_NAME}(?:\s*(?:,|\si|\soraz)\s*{_NAME})*)"
)
_POWIAT = re.compile(r"(?i:\bpowiat\w*\s+)(?P<adj>[a-ząćęłńóśźż\-]+)")
_SPLIT = re.compile(r"\s*(?:,|\si\s|\soraz\s)\s*")
# Words that follow "gmina" but are not a name.
_NOT_NAME = {"Koncesjonariusz", "Koncesjonariusza", "Prezes", "Polska", "Rzeczypospolitej"}
# Leading words that say what kind of gmina follows ("Gminy Miasto Stargard"), not part of its name.
_KIND_WORDS = {"Miasto", "Miasta", "Miejska", "Miejskiej", "Wiejska", "Wiejskiej"}


def read_voltages(section: str) -> tuple[tuple[int, ...], bool]:
    """The kV values named in the text (descending) and whether it names high voltage without a number."""
    kv = {round(float(m.group(1).replace(",", "."))) for m in _VOLTAGE.finditer(section)}
    return tuple(sorted((v for v in kv if v > 0), reverse=True)), bool(_HIGH_VOLTAGE.search(section))


def read_areas(section: str) -> list[tuple[str, str | None]]:
    """(gmina, powiat adjective or None) pairs named in the text, in order, without duplicates.

    A powiat names the gminas listed just before it ("gmina Resko, powiat łobeski"); a list with no powiat
    close behind has None. Only names after the word "gmina" are read, never a street or a locality.
    """
    text = re.sub(r"\s+", " ", section)
    powiats = [(m.start(), m.group("adj").lower()) for m in _POWIAT.finditer(text)]
    found: list[tuple[str, str | None]] = []
    for m in _GMINA_LIST.finditer(text):
        names = [n.strip() for n in _SPLIT.split(m.group("names")) if n.strip()]
        after = next((adj for pos, adj in powiats if m.end() <= pos <= m.end() + 60), None)
        for name in names:
            words = name.split()
            while len(words) > 1 and (words[0] in _KIND_WORDS or words[0].lower().startswith("gmin")):
                words.pop(0)
            name = " ".join(words)
            if name not in _NOT_NAME and (name, after) not in found:
                found.append((name, after))
    return found


def _stem(adjective: str) -> str:
    return adjective.lower()[:-1] if adjective.lower().endswith("i") else adjective.lower()


def _powiat_ok(prg_powiat_name: str, adjective: str) -> bool:
    """`powiat łobeski` (PRG) against the text's `łobeski`, `łobeskim`, `łobeskiego` (the stem before -i)."""
    prg = prg_powiat_name.lower().removeprefix("powiat ").strip()
    return bool(prg) and adjective.lower().startswith(_stem(prg))


def match_gminas(
    areas: Sequence[tuple[str, str | None]], gminas: pd.DataFrame, powiats: pd.DataFrame
) -> tuple[list[str], list[tuple[str, str | None]]]:
    """TERYT codes of the PRG gminas for (name, powiat adjective) pairs, and the pairs that did not match.

    A pair matches when exactly one gmina has the name (and, when the text names a powiat, lies in it).
    A name shared by two gminas of the same powiat (a town and its rural gmina) is ambiguous and left out.
    """
    by_name: dict[str, list[str]] = defaultdict(list)
    for teryt, name in zip(gminas["teryt"].astype(str), gminas["name"], strict=True):
        by_name[name.lower()].append(teryt)
    powiat_name = dict(zip(powiats["teryt"].astype(str), powiats["name"], strict=True))
    found: list[str] = []
    missed: list[tuple[str, str | None]] = []
    for name, adjective in areas:
        candidates = by_name.get(name.lower(), [])
        if adjective is not None:
            candidates = [t for t in candidates if _powiat_ok(powiat_name.get(t[:4], ""), adjective)]
        if len(candidates) == 1:
            if candidates[0] not in found:
                found.append(candidates[0])
        else:
            missed.append((name, adjective))
    return found, missed


@dataclass(frozen=True)
class CheckedArea:
    teryt: str
    kv: tuple[int, ...] | None  # None: the voltages named for the whole licence
    high_voltage: bool


def _parse_kv(text: str) -> tuple[tuple[int, ...] | None, bool]:
    tokens = [t.strip() for t in text.split("/") if t.strip()]
    return (
        tuple(int(t) for t in tokens if t.isdigit()) if tokens else None,
        "WN" in tokens,
    )


def load_checked_areas(path: Path | None = None) -> dict[str, list[CheckedArea]]:
    """The hand-checked areas: licence `dkn` -> gminas with their voltages (`config/ure_osd_areas.csv`)."""
    path = path or get_settings().config_dir / AREAS_CSV_NAME
    if not path.exists():
        return {}
    out: dict[str, list[CheckedArea]] = defaultdict(list)
    with path.open(encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(line for line in fh if not line.startswith("#")):
            kv, wn = _parse_kv(row.get("kv") or "")
            out[row["dkn"].strip()].append(CheckedArea(row["teryt"].strip(), kv, wn))
    return dict(out)


def build_operators(
    table: pd.DataFrame,
    gminas: pd.DataFrame,
    powiats: pd.DataFrame,
    checked: dict[str, list[CheckedArea]] | None = None,
) -> tuple[list[Operator], dict[str, int]]:
    """Operators with a placed area, and counts for the log (`total`, `placed`, `checked`, `no_section`)."""
    checked = load_checked_areas() if checked is None else checked
    known = set(gminas["teryt"].astype(str))
    stats = {"total": len(table), "placed": 0, "checked": 0, "no_section": 0}
    operators: list[Operator] = []
    for row in table.to_dict("records"):
        dkn, section = str(row["dkn"]), str(row["section1"])
        kv, high = read_voltages(section)
        if not section:
            stats["no_section"] += 1
        if dkn in checked:
            groups: dict[tuple[tuple[int, ...], bool], list[str]] = defaultdict(list)
            for area in checked[dkn]:
                if area.teryt in known:
                    groups[
                        (kv if area.kv is None else area.kv, high if area.kv is None else area.high_voltage)
                    ].append(area.teryt)
            is_checked = True
        else:
            teryts, _ = match_gminas(read_areas(section), gminas, powiats)
            groups = {(kv, high): teryts} if teryts else {}
            is_checked = False
        if not groups:
            continue
        stats["placed"] += 1
        stats["checked"] += is_checked
        for (group_kv, group_high), teryts in groups.items():
            operators.append(
                Operator(
                    dkn,
                    str(row["name"]),
                    str(row["licence"]),
                    str(row["valid_to"]),
                    group_kv,
                    group_high,
                    tuple(teryts),
                    is_checked,
                )
            )
    return operators, stats


def load_osd_layer(store: SnapshotStore, spec: SourceSpec, admin: Any) -> OsdLayer | None:
    """The OSDp layer for the run, or None when no good snapshot exists (the fact is then missing).

    `admin` is the PRG table (`level`, `teryt`, `name`, `geometry`, EPSG:2180).
    """
    snapshot = store.latest_good("ure_osd")
    if snapshot is None:
        return None
    table = UreOsdConnector(spec).parse(snapshot)
    gminas = admin[admin["level"] == "gmina"]
    powiats = admin[admin["level"] == "powiat"]
    operators, stats = build_operators(table, gminas, powiats)
    live = [
        op
        for op in operators
        if not op.valid_to or op.valid_to >= snapshot.fetched_at.astimezone(UTC).date().isoformat()
    ]
    log.info(
        "ure_osd: %d operators, %d placed on gminas (%d hand-checked), %d valid, %d without licence text",
        stats["total"],
        stats["placed"],
        stats["checked"],
        len(live),
        stats["no_section"],
    )
    pairs = [(str(t), g) for t, g in zip(gminas["teryt"], gminas.geometry, strict=True)]
    return OsdLayer.build("ure_osd", snapshot.fetched_at, pairs, live)
