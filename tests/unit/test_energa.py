"""Energa load-capacity PDF: joining the station lists (Tabela 2.1) with the group values (Tabela 2.3).

The tables below copy the shape pdfplumber returns for the PDFs of 31.08.2026 and 30.11.2026 (header rows, branch
headings, cells wrapped with newlines, a group split across pages). The PDFs are not committed (2.4 MB each).
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pandas as pd
import pytest

from dclh_pipeline.snapshots import SnapshotStore
from dclh_pipeline.sources.base import DocumentNotFoundError
from dclh_pipeline.sources.energa import EnergaConnector, capacity_table, load_capacity_link

FIRST_PAGE = "INFORMACJA\nO WARTOŚCI ŁĄCZNEJ DOSTĘPNEJ ODBIORCZEJ MOCY\n(STAN NA DZIEŃ 31.08.2026 ROKU)\n"
GROUPS_HEADER = ["Nr grupy", "Nazwa grupy", "Model sieci na 2026r.", "Zmiany w kolejnych latach\ni uwagi"]
VALUES_HEADER = [
    ["Nr grupy", "Nazwa grupy", "Rok", None, None, None, None, None, None],
    [None, None, "2026", "2027", "2028", "2029", "2030", "2031", "2035"],
]


def _tables(values: list[list[Any]] | None = None) -> list[list[list[Any]]]:
    page_5 = [
        GROUPS_HEADER,
        ["ENERGA-OPERATOR S.A. Oddział Koszalin", None, None, None],
        ["1", "Dunowo", "Białogard, Dunowo, Kalisz\nPomorski, Kołobrzeg 6 Dywizji", "Mielno (2028-2035)"],
        ["2", "Świdwin", "Barwice, Grzmiąca", ""],
    ]
    page_6 = [  # group 2 continues on the next page: no number, no name
        GROUPS_HEADER,
        [None, None, "Połczyn Zdrój", ""],
        ["36", "Kutno 1", "Kutno sekcja 1, Bożepole*", ""],
        ["37", "Kutno 2", "Kutno sekcja 2", ""],
    ]
    abbreviations = [["Skrót", "Nazwa stacji WN"], ["BLG", "Białogard"]]
    group_values = values or [
        ["1", "Dunowo", "40", "220", "220", "220", "220", "230", "250"],
        ["2", "Świdwin", "0", "120", "155", "155", "155", "155", "155"],
        ["36", "Kutno 1", "25", "25", "25", "25", "25", "20", "115"],
        ["37", "Kutno 2", "15", "15", "20", "85", "85", "35", "-"],
    ]
    return [page_5, page_6, abbreviations, [*VALUES_HEADER, *group_values]]


def test_each_station_gets_its_groups_first_year_value() -> None:
    table = capacity_table(FIRST_PAGE, _tables())
    by_name = dict(zip(table["gpz_name"], table["published_mw"], strict=True))
    assert by_name["Białogard"] == 40.0
    assert by_name["Kalisz Pomorski"] == 40.0  # a name wrapped across two lines
    assert by_name["Kołobrzeg 6 Dywizji"] == 40.0
    assert by_name["Połczyn Zdrój"] == 0.0  # the group continued on the next page; 0 MW is a real value
    assert "Mielno" not in by_name  # joins the group only in 2028
    assert set(table["dso"]) == {"energa"}
    assert set(table["as_of"]) == {pd.Timestamp("2026-08-31")}
    note = table.loc[table["gpz_name"] == "Barwice", "note"].iloc[0]
    assert note == "grupa 2 Świdwin: moc wspólna grupy węzłów 110 kV, rok 2026"


def test_two_sections_of_one_station_count_once() -> None:
    table = capacity_table(FIRST_PAGE, _tables())
    kutno = table[table["gpz_name"].str.startswith("Kutno")]
    assert list(kutno["gpz_name"]) == ["Kutno sekcja 1"]  # "sekcja 2" is the same OSM station
    assert list(kutno["group_no"]) == [36]


def test_a_group_without_a_value_fails() -> None:
    values = [["1", "Dunowo", "40", "", "", "", "", "", ""], ["2", "Świdwin", "0", "", "", "", "", "", ""]]
    with pytest.raises(ValueError, match=r"groups \[36, 37\] have stations but no value"):
        capacity_table(FIRST_PAGE, _tables(values))


def test_a_value_that_is_not_a_number_fails() -> None:
    values = [["1", "Dunowo", "b.d.", "", "", "", "", "", ""]]
    with pytest.raises(ValueError, match=r"group 1 has value 'b\.d\.' for 2026"):
        capacity_table(FIRST_PAGE, _tables(values))


def test_missing_date_or_tables_fail() -> None:
    with pytest.raises(ValueError, match="stan na dzień"):
        capacity_table("INFORMACJA", _tables())
    with pytest.raises(ValueError, match="found 0 station groups and 0 group values"):
        capacity_table(FIRST_PAGE, [])


# The edition of 30.11.2026: other title, footnote marks in the headers, no 2035, the values over two pages.
NEW_FIRST_PAGE = (
    "INFORMACJA\nO WARTOŚCI ŁĄCZNEJ DOSTĘPNEJ MOCY PRZYŁĄCZENIOWEJ [MW]\n"
    "DLA ODBIORCÓW PRZYŁĄCZANYCH DO SIECI ENERGA-OPERATOR SA\n(STAN NA DZIEŃ 30.11.2026 ROKU)\n"
)
NEW_GROUPS_HEADER = [
    "Nr\ngrupy**",
    "Nazwa grupy",
    "Model sieci na 2026 r.",
    "Zmiany w kolejnych latach\ni uwagi",
]
NEW_VALUES_HEADER = [
    ["Nr grupy*", "Nazwa grupy", "Rok", None, None, None, None, None],
    [None, None, "2026", "2027", "2028", "2029", "2030", "2031"],
]


def _new_tables() -> list[list[list[Any]]]:
    return [
        [
            NEW_GROUPS_HEADER,
            ["Energa-Operator S.A. Oddział Koszalin", None, None, None],
            ["1", "Dunowo", "Białogard, Dunowo", "Mielno (2028-2031)"],
            ["48", "Jarocin", "Jarocin Wschód", ""],
        ],
        [*NEW_VALUES_HEADER, ["1", "Dunowo", "45", "150", "155", "155", "155", "155"]],
        [*NEW_VALUES_HEADER, ["48", "Jarocin", "0", "20", "20", "55", "50", "0"]],
    ]


def test_the_edition_of_november_2026_is_read() -> None:
    table = capacity_table(NEW_FIRST_PAGE, _new_tables())
    assert dict(zip(table["gpz_name"], table["published_mw"], strict=True)) == {
        "Białogard": 45.0,
        "Dunowo": 45.0,
        "Jarocin Wschód": 0.0,  # published as zero, on the second page of the values
    }
    assert set(table["as_of"]) == {pd.Timestamp("2026-11-30")}


@pytest.mark.parametrize(("lost", "message"), [(0, "found 0 station groups"), (2, r"\[48\] have stations")])
def test_a_document_with_a_lost_page_fails(lost: int, message: str) -> None:
    tables = _new_tables()
    del tables[lost]
    with pytest.raises(ValueError, match=message):
        capacity_table(NEW_FIRST_PAGE, tables)


def test_a_lost_page_of_stations_fails() -> None:
    tables = _new_tables()
    del tables[0][3]
    with pytest.raises(ValueError, match=r"groups \[48\] have a value but no stations"):
        capacity_table(NEW_FIRST_PAGE, tables)


def test_repeated_groups_and_mixed_years_fail() -> None:
    twice = _new_tables()
    twice[2].append(["1", "Dunowo", "5", "", "", "", "", ""])
    with pytest.raises(ValueError, match="group 1 has two values"):
        capacity_table(NEW_FIRST_PAGE, twice)
    listed_twice = _new_tables()
    listed_twice[0].append(["1", "Dunowo", "Tychowo", ""])
    with pytest.raises(ValueError, match="group 1 is listed twice"):
        capacity_table(NEW_FIRST_PAGE, listed_twice)
    years = _new_tables()
    years[2][1] = [None, None, "2027", "2028", "2029", "2030", "2031", "2032"]
    with pytest.raises(ValueError, match="starts with 2026 on one page, 2027"):
        capacity_table(NEW_FIRST_PAGE, years)


@pytest.mark.parametrize("bad", ["", "-", "-5", "nan", "inf", "12 MW"])
def test_a_missing_or_impossible_value_is_never_taken_for_zero(bad: str) -> None:
    tables = _new_tables()
    tables[1][2][2] = bad
    with pytest.raises(ValueError, match="group 1 has value"):
        capacity_table(NEW_FIRST_PAGE, tables)


def test_the_generation_document_is_refused() -> None:
    first = NEW_FIRST_PAGE.replace("DLA ODBIORCÓW", "DLA ŹRÓDEŁ WYTWÓRCZYCH")
    with pytest.raises(ValueError, match="about loads"):
        capacity_table(first, _new_tables())


def _link(file: str, title: str) -> str:
    return f'<div><a href="https://cdn.example/{file}" class="nav"><div> <h3 class="h">{title}</h3></div></a></div>'


LOADS = _link(
    "dla_odbiorcow_30_11_2026_v2.pdf",
    "Informacja o wartości łącznej dostępnej odbiorczej mocy\n przyłączeniowej w sieci",
)
OTHERS = _link(
    "generacja.pdf", "Informacja o wartości łącznej dostępnej wytwórczej mocy przyłączeniowej"
) + _link(
    "magazyny.pdf", "Informacja o wartości łącznej dostępnej mocy przyłączeniowej dla magazynów energii"
)


def test_the_load_document_is_found_by_its_title() -> None:
    assert load_capacity_link(OTHERS + LOADS) == "https://cdn.example/dla_odbiorcow_30_11_2026_v2.pdf"


@pytest.mark.parametrize("page", [OTHERS, LOADS + LOADS.replace("_v2", "_v3")])
def test_no_link_or_two_different_ones_fail(page: str) -> None:
    with pytest.raises(DocumentNotFoundError):
        load_capacity_link(page)


class _Site:
    """Stands in for PoliteClient: the page links the PDF; `pdf` is what its address answers."""

    pdf = b"%PDF-1.7 synthetic"

    def get(self, url: str, **_: Any) -> Any:
        return SimpleNamespace(text=LOADS, content=self.pdf, raise_for_status=lambda: None)


def test_fetch_keeps_the_last_good_version_when_the_answer_is_no_pdf(tmp_path: Path) -> None:
    connector = EnergaConnector(SimpleNamespace(id="energa"))  # type: ignore[arg-type]
    store = SnapshotStore(tmp_path)
    site = _Site()
    good = store.mark_good(connector.fetch(site, store))  # type: ignore[arg-type]
    assert connector.fetch(site, store).new_content is False  # type: ignore[arg-type]
    site.pdf = b"<html>Przerwa techniczna</html>"
    with pytest.raises(ValueError, match="did not return a PDF"):
        connector.fetch(site, store)  # type: ignore[arg-type]
    current = store.current("energa")
    assert current is not None and current.sha256 == good.sha256
