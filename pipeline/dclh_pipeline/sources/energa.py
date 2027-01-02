"""Energa-Operator: the statutory load-capacity PDF, per group of coherent 110 kV nodes (Phase 3).

Since the 30.04.2026 amendment Energa publishes "Informacja o wartości łącznej dostępnej odbiorczej mocy
przyłączeniowej" on its "Informacje o stanie przyłączeń" page (verified 02.01.2027, `docs/SOURCES.md`). Two
tables matter. Their numbers, file name and header details change between editions, so they are recognised by
their columns:

- Stations (Tabela 2.1 in the edition of 31.08.2026, 1.1 in that of 30.11.2026): each group (number, name) and
  the 110 kV stations in it ("Model sieci na 2026 r."). Stations that join a group later ("Mielno
  (2028-2031)") are left out: they do not exist yet.
- Values (Tabela 2.3, now 1.3, over one or more pages): the available load capacity of each group in MW, per
  year.

A document that is incomplete in any way is refused as a whole, so the last good edition stays in use.

The capacity is shared by the whole group, so every station in a group gets the group's value for the first
year (the current state), with the group named in the note. That is a 110 kV-level signal, the one the brief
asked for, but still not a promise for one 60 MW site.
"""

from __future__ import annotations

import html
import math
import re
from datetime import date
from typing import Any
from urllib.parse import urljoin

import pandas as pd
import pdfplumber

from dclh_pipeline.http import PoliteClient
from dclh_pipeline.model.gpz_match import normalise_name
from dclh_pipeline.snapshots import Snapshot, SnapshotStore
from dclh_pipeline.sources.base import DocumentNotFoundError, Source

PAGE_URL = "https://energa-operator.pl/przylaczenie-do-sieci/informacje-o-stanie-przylaczen"
COLUMNS = ["dso", "gpz_name", "published_mw", "as_of", "note", "group_no", "group_name"]
_ANCHOR = re.compile(r'<a\s[^>]*?href="([^"]+\.pdf[^"]*)"[^>]*>(.*?)</a>', re.IGNORECASE | re.DOTALL)
_TAG = re.compile(r"<[^>]+>")
# The page also links the same document for generation ("wytwórczej mocy") and for storage ("dla magazynów").
_LOAD_TITLE = re.compile(r"dostępnej odbiorczej mocy przyłączeniowej", re.IGNORECASE)
_LOAD_DOCUMENT = re.compile(r"ODBIORCZEJ MOCY|DLA ODBIORCÓW", re.IGNORECASE)
_AS_OF = re.compile(r"STAN NA DZIEŃ\s+(\d{1,2})\.(\d{1,2})\.(\d{4})", re.IGNORECASE)
_YEAR = re.compile(r"20\d\d")


class EnergaConnector(Source):
    id = "energa"

    def fetch(self, client: PoliteClient, store: SnapshotStore) -> Snapshot:
        """Find the load-capacity PDF on the page and store it. The link redirects to a signed CDN URL."""
        page = client.get(PAGE_URL)
        page.raise_for_status()
        url = load_capacity_link(page.text)
        resp = client.get(url, follow_redirects=True)
        resp.raise_for_status()
        if not resp.content.startswith(b"%PDF"):
            raise ValueError(f"energa: {url} did not return a PDF")
        return store.save(self.id, resp.content, suffix=".pdf", url=url)

    def parse(self, snapshot: Snapshot) -> pd.DataFrame:
        with pdfplumber.open(snapshot.path) as pdf:
            first_text = pdf.pages[0].extract_text() or ""
            tables = [t for page in pdf.pages for t in page.extract_tables()]
        return capacity_table(first_text, tables)


def load_capacity_link(page_html: str) -> str:
    """The address of the load document, found by its title: the file name changes every edition."""
    links = {
        urljoin(PAGE_URL, html.unescape(href))
        for href, content in _ANCHOR.findall(page_html)
        if _LOAD_TITLE.search(" ".join(html.unescape(_TAG.sub(" ", content)).split()))
    }
    if len(links) != 1:
        raise DocumentNotFoundError(f"energa: {len(links)} load-capacity PDFs linked on the page, expected 1")
    return links.pop()


def capacity_table(first_page_text: str, tables: list[list[list[Any]]]) -> pd.DataFrame:
    """Join the station lists with the group values. Pure, for tests."""
    m = _AS_OF.search(first_page_text)
    if not m:
        raise ValueError("energa: no 'stan na dzień dd.mm.rrrr' on the first page")
    if not _LOAD_DOCUMENT.search(" ".join(first_page_text.split())):
        raise ValueError("energa: the first page does not say that the document is about loads")
    as_of = pd.Timestamp(date(int(m.group(3)), int(m.group(2)), int(m.group(1))))
    groups = _station_groups(tables)
    values, year = _group_values(tables)
    if not groups or not values:
        raise ValueError(f"energa: found {len(groups)} station groups and {len(values)} group values")
    missing = sorted(set(groups) - set(values))
    if missing:
        raise ValueError(f"energa: groups {missing} have stations but no value")
    without_stations = sorted(set(values) - set(groups))
    if without_stations:  # a page of the station list was not read
        raise ValueError(f"energa: groups {without_stations} have a value but no stations")
    rows: list[dict[str, object]] = []
    seen: set[str] = set()
    for no, (group_name, stations) in sorted(groups.items()):
        mw = values[no]
        for station in stations:
            key = normalise_name(station)
            if key in seen:  # a station listed in two groups: keep the first, as the matcher needs one name
                continue
            seen.add(key)
            rows.append(
                {
                    "dso": "energa",
                    "gpz_name": station,
                    "published_mw": mw,
                    "as_of": as_of,
                    "note": f"grupa {no} {group_name}: moc wspólna grupy węzłów 110 kV, rok {year}",
                    "group_no": no,
                    "group_name": group_name,
                }
            )
    table = pd.DataFrame(rows, columns=COLUMNS)
    table["published_mw"] = table["published_mw"].astype("float64")
    return table


def _cell(value: Any) -> str:
    return " ".join(str(value or "").split())


def _header(value: Any) -> str:
    """A header cell without its footnote marks ("Nr grupy**" -> "Nr grupy")."""
    return _cell(value).rstrip("* ")


def _station_groups(tables: list[list[list[Any]]]) -> dict[int, tuple[str, list[str]]]:
    """The station list: {group number: (group name, stations in the current model)}.

    Cells wrap at word boundaries, so joining the lines with a space restores names like "Kalisz Pomorski".
    A row without a number continues the group above it (a group split across pages).
    """
    groups: dict[int, tuple[str, list[str]]] = {}
    last: int | None = None
    for table in tables:
        if not table or len(table[0]) != 4 or not _cell(table[0][2]).startswith("Model sieci"):
            continue
        for row in table[1:]:
            no_text, name, stations_text = _cell(row[0]), _cell(row[1]), _cell(row[2])
            if no_text.isdigit():
                last = int(no_text)
                if last in groups:
                    raise ValueError(f"energa: group {last} is listed twice")
                groups[last] = (name, [])
            elif no_text or name or not stations_text or last is None:
                continue  # a branch heading ("ENERGA-OPERATOR S.A. Oddział Olsztyn") or an empty row
            stations = groups[last][1]
            stations.extend(s.strip() for s in stations_text.split(",") if s.strip())
    empty = sorted(no for no, (_, stations) in groups.items() if not stations)
    if empty:
        raise ValueError(f"energa: groups {empty} have no stations")
    return groups


def _group_values(tables: list[list[list[Any]]]) -> tuple[dict[int, float], int]:
    """The values: {group number: MW in the first year listed}, and that year. The table can span pages."""
    values: dict[int, float] = {}
    year: int | None = None
    for table in tables:
        header = [_header(c) for c in table[0]] if table else []
        if len(header) < 3 or header[0] != "Nr grupy" or header[2] != "Rok":
            continue
        years = [int(c) for c in map(_cell, table[1] if len(table) > 1 else []) if _YEAR.fullmatch(c)]
        if not years:
            raise ValueError("energa: the value table has no year row")
        if year not in (None, years[0]):
            raise ValueError(f"energa: the value table starts with {year} on one page, {years[0]} on another")
        year = years[0]
        for row in table[2:]:
            no_text, first = _cell(row[0]), _cell(row[2]).replace(",", ".")
            if not no_text.isdigit():
                continue
            try:
                mw = float(first)
            except ValueError as exc:
                raise ValueError(f"energa: group {no_text} has value {first!r} for {year}") from exc
            if not math.isfinite(mw) or mw < 0:
                raise ValueError(f"energa: group {no_text} has value {first!r} for {year}")
            if int(no_text) in values:
                raise ValueError(f"energa: group {no_text} has two values")
            values[int(no_text)] = mw
    if year is None:
        return {}, 0
    return values, year
