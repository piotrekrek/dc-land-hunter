"""Private distribution operators (B5.2): the URE register, licence section 1, the match to gminas, the fact and the card line."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pandas as pd
import pytest
from shapely.geometry import box
from shapely.geometry.base import BaseGeometry

from dclh_pipeline.config import SourceSpec, load_scoring
from dclh_pipeline.http import PoliteClient
from dclh_pipeline.model.features import SiteLayers, build_site_features
from dclh_pipeline.model.osd import Operator, OsdLayer, osd_private_facts
from dclh_pipeline.model.sites import Site
from dclh_pipeline.rtb import PowerEvidence, propose_rag
from dclh_pipeline.rtb_facts import facts_table
from dclh_pipeline.scoring.engine import score_site
from dclh_pipeline.settings import get_settings
from dclh_pipeline.snapshots import SnapshotStore
from dclh_pipeline.sources import ure_osd
from dclh_pipeline.sources.ure_osd import (
    AREAS_CSV_NAME,
    CheckedArea,
    UreOsdConnector,
    build_operators,
    load_checked_areas,
    match_gminas,
    read_areas,
    read_voltages,
    section1_text,
    select_operators,
)

FIXTURES = Path(__file__).parents[1] / "fixtures/ure_osd"
SPEC = SourceSpec(id="ure_osd", name="URE", used_for="t", plan="mvp", cadence="static")
SECTIONS: dict[str, dict[str, str]] = json.loads((FIXTURES / "sections.json").read_text(encoding="utf-8"))
REGISTER: list[dict[str, Any]] = json.loads((FIXTURES / "register_sample.json").read_text(encoding="utf-8"))
AS_OF = datetime(2026, 12, 19, tzinfo=UTC)


# -- the register -------------------------------------------------------------------------------------------


def test_select_operators_keeps_companies_and_drops_the_public_network_and_persons() -> None:
    rows = [
        *REGISTER,
        {"nazwa": "Jan Kowalski Zakład Elektryczny", "rodzajOperatora": "OSDe", "dkn": 1, "plik": "u"},
        {"nazwa": "Katarzyna Nowak, Jan Nowak ADM s.c.", "rodzajOperatora": "OSDe", "dkn": 2, "plik": "u"},
        {"nazwa": "Gaz Sp. z o.o.", "rodzajOperatora": "OSDg", "dkn": 3, "plik": "u"},
    ]
    kept = select_operators(rows)
    names = {o["name"] for o in kept}
    assert any("JSW Koks" in n for n in names)
    assert not any("PGE Dystrybucja" in n or "Polskie Sieci" in n for n in names)
    assert not any("Kowalski" in n or "Nowak" in n or n.startswith("Gaz") for n in names)
    one = next(o for o in kept if "JSW Koks" in o["name"])
    assert set(one) == {"dkn", "name", "seat_voivodeship", "valid_to", "licence", "plik"}
    assert one["licence"] == "PEE/136/1197/U/1/2/99/AS"


def test_legal_form_accepts_the_spellings_the_register_uses() -> None:
    rows = [
        {"nazwa": n, "rodzajOperatora": "OSDe", "dkn": i, "plik": "u"}
        for i, n in enumerate(["ESV5 Sp .z o.o.", "Bumar-Łabędy SA", "Akademia Śląska", "Marta Sa"])
    ]
    assert [o["name"] for o in select_operators(rows)] == [
        "ESV5 Sp .z o.o.",
        "Bumar-Łabędy SA",
        "Akademia Śląska",
    ]


# -- fetch: a polite, cached, reduced snapshot --------------------------------------------------------------


def _fetch_setup(
    store: SnapshotStore,
    make_client: Callable[..., PoliteClient],
    monkeypatch: pytest.MonkeyPatch,
    *,
    broken: str | None = None,
) -> tuple[UreOsdConnector, PoliteClient, list[str], list[float]]:
    asked: list[str] = []
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        asked.append(request.url.path)
        if request.url.path.endswith("operatorelectricitysystem"):
            return httpx.Response(200, json=REGISTER)
        if broken and request.url.path.endswith(broken):
            return httpx.Response(404)
        return httpx.Response(200, content=b"%PDF-1.4 fake")

    def section(pdf: Path) -> str:
        return next(v["section1"] for v in SECTIONS.values() if v["section1"])  # a stand-in for pdfplumber

    monkeypatch.setattr(ure_osd, "licence_section1", section)
    connector = UreOsdConnector(SPEC, pdf_interval_s=2.6, sleep=sleeps.append, min_operators=3)
    return connector, make_client(handler, retries=0), asked, sleeps


def test_fetch_saves_only_the_reduced_fields_and_waits_between_licences(
    store: SnapshotStore, make_client: Callable[..., PoliteClient], monkeypatch: pytest.MonkeyPatch
) -> None:
    connector, client, asked, sleeps = _fetch_setup(store, make_client, monkeypatch)
    snapshot = connector.fetch(client, store)
    text = snapshot.path.read_text(encoding="utf-8")
    for secret in ("0000000000", "000000000", "Przykładowa", "00-000", '"nip"', '"regon"', '"adres"'):
        assert secret not in text
    doc = json.loads(text)
    assert {o["dkn"] for o in doc["operators"]} == {
        str(r["dkn"]) for r in REGISTER if r["rodzajOperatora"] == "OSDe"
    } - {str(r["dkn"]) for r in REGISTER if "PGE" in r["nazwa"]}
    assert all(
        set(o) == {"dkn", "name", "seat_voivodeship", "valid_to", "licence", "section1"}
        for o in doc["operators"]
    )
    licences = [p for p in asked if "download" in p]
    assert len(licences) == len(doc["operators"])
    assert sleeps == [2.6] * len(licences)  # 23 requests a minute, under the register's 25
    table = connector.parse(snapshot)
    assert len(table) == len(doc["operators"])


def test_a_second_fetch_reads_the_licences_from_the_cache(
    store: SnapshotStore, make_client: Callable[..., PoliteClient], monkeypatch: pytest.MonkeyPatch
) -> None:
    connector, client, asked, sleeps = _fetch_setup(store, make_client, monkeypatch)
    connector.fetch(client, store)
    first = len([p for p in asked if "download" in p])
    connector.fetch(client, store)
    assert len([p for p in asked if "download" in p]) == first  # no licence downloaded twice
    assert len(sleeps) == first  # and no waiting for cached ones


def test_one_unreadable_licence_does_not_lose_the_others_but_many_fail_the_run(
    store: SnapshotStore, make_client: Callable[..., PoliteClient], monkeypatch: pytest.MonkeyPatch
) -> None:
    some = REGISTER[0]["plik"].rsplit("/", 1)[1]
    connector, client, _, _ = _fetch_setup(store, make_client, monkeypatch, broken=some)
    monkeypatch.setattr(ure_osd, "MAX_PDF_FAILURES", 0.5)
    snapshot = connector.fetch(client, store)
    sections = {o["dkn"]: o["section1"] for o in json.loads(snapshot.path.read_text("utf-8"))["operators"]}
    assert "" in sections.values() and any(sections.values())
    monkeypatch.setattr(ure_osd, "MAX_PDF_FAILURES", 0.0)
    with pytest.raises(ValueError, match="unreadable"):
        connector.fetch(client, store)


def test_a_register_with_too_few_operators_is_not_saved(
    store: SnapshotStore, make_client: Callable[..., PoliteClient], monkeypatch: pytest.MonkeyPatch
) -> None:
    connector, client, _, _ = _fetch_setup(store, make_client, monkeypatch)
    connector.min_operators = 50
    with pytest.raises(ValueError, match="operators with a legal form"):
        connector.fetch(client, store)
    assert store.latest("ure_osd") is None


# -- licence section 1 --------------------------------------------------------------------------------------


def test_section1_is_cut_before_the_conditions() -> None:
    page = (
        "DECYZJA\n1. Przedmiot i zakres działalności\nDystrybucja w gminie Resko, powiat łobeski, siecią 110 kV.\n"
        "2. Warunki wykonywania działalności.\n2.1 Warunki ogólne 15 kV"
    )
    text = section1_text(page)
    assert text.startswith("1. Przedmiot") and "Resko" in text and "Warunki" not in text
    assert section1_text("A decision with no such section") == ""


def test_voltages_and_high_voltage_without_a_number() -> None:
    assert read_voltages(SECTIONS["1197"]["section1"]) == ((110, 6), False)
    assert read_voltages("sieciami 110kV. 15kV, 6,3 kV oraz 0,4 kV") == ((110, 15, 6), False)
    assert read_voltages(SECTIONS["9256"]["section1"]) == ((), True)  # "sieci ... wysokiego napięcia"
    assert read_voltages("stacji transformatorowych WN/Sn oraz sieci 6 kV") == (
        (6,),
        False,
    )  # WN/Sn is no network


@pytest.mark.parametrize(
    ("dkn", "expected"),
    [
        ("71628", [("Resko", "łobeski")]),
        ("1345", [("Kisielice", None)]),
        ("9256", [("Brzeg Dolny", "wołowski")]),
        (
            "1197",
            [("Dąbrowa Górnicza", None)],
        ),  # a semicolon list: only the first name is read; the CSV has the rest
    ],
)
def test_areas_are_read_after_the_word_gmina_with_the_powiat_behind_them(
    dkn: str, expected: list[tuple[str, str | None]]
) -> None:
    assert read_areas(SECTIONS[dkn]["section1"]) == expected


def test_areas_ignore_powiat_voivodeship_and_street_words() -> None:
    names = [n for n, _ in read_areas(SECTIONS["71628"]["section1"])]
    assert names == ["Resko"]  # not "powiat łobeski", "województwo zachodniopomorskie" or "za pomocą sieci"


def test_a_gmina_list_with_several_names() -> None:
    text = "na terenie gmin Korytnica, Wierzbno, Dobre i Stanisławów sieciami wysokiego i średniego napięcia"
    assert read_areas(text) == [
        ("Korytnica", None),
        ("Wierzbno", None),
        ("Dobre", None),
        ("Stanisławów", None),
    ]
    assert read_areas("Gminy Miasto Stargard i Gminy Kobylanka") == [("Stargard", None), ("Kobylanka", None)]


# -- the match to PRG gminas --------------------------------------------------------------------------------


def _prg() -> tuple[pd.DataFrame, pd.DataFrame]:
    gminas = pd.DataFrame(
        {
            "teryt": [
                "3218043",
                "3218011",
                "0222013",
                "2465011",
                "1213011",
                "1213062",
                "1001042",
                "0211022",
                "0211011",
            ],
            "name": [
                "Resko",
                "Lipiany",
                "Brzeg Dolny",
                "Dąbrowa Górnicza",
                "Oświęcim",
                "Oświęcim",
                "Kleszczów",
                "Lubin",
                "Lubin",
            ],
        }
    )
    powiats = pd.DataFrame(
        {
            "teryt": ["3218", "0222", "2465", "1213", "1001", "0211"],
            "name": [
                "powiat łobeski",
                "powiat wołowski",
                "Dąbrowa Górnicza",
                "powiat oświęcimski",
                "powiat bełchatowski",
                "powiat lubiński",
            ],
        }
    )
    return gminas, powiats


def test_match_uses_the_powiat_and_leaves_ambiguous_names_out() -> None:
    gminas, powiats = _prg()
    found, missed = match_gminas(
        [
            ("Resko", "łobeski"),
            ("Brzeg Dolny", "wołowskim"),
            ("Dąbrowa Górnicza", None),
            ("Kleszczów", "łobeski"),
        ],
        gminas,
        powiats,
    )
    assert found == ["3218043", "0222013", "2465011"]
    assert missed == [("Kleszczów", "łobeski")]  # right name, wrong powiat
    found, missed = match_gminas([("Oświęcim", "oświęcimski"), ("Nigdzie", None)], gminas, powiats)
    assert found == [] and len(missed) == 2  # a town and its rural gmina share the name: not guessed


def test_hand_checked_areas_replace_the_parser_and_carry_their_own_voltages() -> None:
    gminas, powiats = _prg()
    table = pd.DataFrame(
        [
            {
                "dkn": "90",
                "name": "Orlen X",
                "seat_voivodeship": "m",
                "valid_to": "2030-01-01",
                "licence": "L/1",
                "section1": "gmina Resko 110 kV 6 kV",
            },
            {
                "dkn": "7",
                "name": "Auto Sp. z o.o.",
                "seat_voivodeship": "m",
                "valid_to": "",
                "licence": "L/2",
                "section1": "w gminie Resko, powiat łobeski, siecią 15 kV",
            },
            {
                "dkn": "8",
                "name": "Nowhere Sp. z o.o.",
                "seat_voivodeship": "m",
                "valid_to": "",
                "licence": "L/3",
                "section1": "zakład w Zawierciu",
            },
        ]
    )
    checked = {
        "90": [
            CheckedArea("2465011", (110, 6), False),
            CheckedArea("0222013", (6,), False),
            CheckedArea("9999999", None, False),
        ]
    }
    ops, stats = build_operators(table, gminas, powiats, checked)
    assert stats == {"total": 3, "placed": 2, "checked": 1, "no_section": 0}
    by = {(o.dkn, o.kv): o for o in ops}
    assert by[("90", (110, 6))].teryts == ("2465011",) and by[("90", (110, 6))].checked
    assert by[("90", (6,))].teryts == ("0222013",)  # same licence, medium voltage only in the other gmina
    assert by[("7", (15,))].teryts == ("3218043",) and not by[("7", (15,))].checked  # parsed from the text
    assert not any(o.dkn == "8" for o in ops)  # no gmina named: left out, not guessed


def test_the_checked_csv_is_well_formed_and_holds_no_personal_data() -> None:
    areas = load_checked_areas()
    assert len(areas) >= 30
    for dkn, rows in areas.items():
        assert dkn.isdigit()
        assert all(len(a.teryt) == 7 and a.teryt.isdigit() for a in rows)
    raw = (get_settings().config_dir / AREAS_CSV_NAME).read_text(encoding="utf-8")
    assert raw.splitlines()[5] == "dkn,teryt,kv,note"  # no name, NIP, REGON or address column
    assert any(a.high_voltage for rows in areas.values() for a in rows)  # "WN" rows parse
    assert any(a.kv == (110, 6) for rows in areas.values() for a in rows)


# -- the fact -----------------------------------------------------------------------------------------------


def _op(
    dkn: str,
    name: str,
    kv: tuple[int, ...],
    teryts: tuple[str, ...],
    *,
    checked: bool = False,
    high: bool = False,
) -> Operator:
    return Operator(dkn, name, "L/1", "2031-12-31", kv, high, teryts, checked)


def _layer(ops: list[Operator]) -> OsdLayer:
    gminas = [("A", box(0, 0, 1000, 1000)), ("B", box(1000, 0, 2000, 1000)), ("C", box(5000, 0, 6000, 1000))]
    return OsdLayer.build("ure_osd", AS_OF, gminas, ops)


def _site(geom: BaseGeometry) -> Site:
    return Site("s1", None, ("p1",), geom, 12.0, 0.9, 72.0, False)


def test_the_site_gets_the_operators_of_the_gmina_covering_most_of_it() -> None:
    layer = _layer(
        [
            _op("1", "Alfa Sp. z o.o.", (15,), ("A",)),
            _op("2", "Beta S.A.", (110, 6), ("A",), checked=True),
            _op("3", "Gamma S.A.", (110,), ("B",)),
        ]
    )
    facts = osd_private_facts(box(100, 100, 900, 900), layer)
    names = facts["osd_private_in_gmina"]
    assert (
        names is not None and names.value == "Beta S.A. (110/6 kV); Alfa Sp. z o.o. (15 kV)"
    )  # 110 kV first
    assert names.source_id == "ure_osd" and names.as_of == AS_OF and names.confidence == "estimated"
    flag = facts["osd_private_110kv_in_gmina"]
    assert flag is not None and flag.value is True
    straddling = osd_private_facts(box(800, 100, 1100, 900), layer)  # 200 m in A, 100 m in B: A wins
    assert straddling["osd_private_in_gmina"] is not None
    assert "Gamma" not in str(straddling["osd_private_in_gmina"].value)  # type: ignore[union-attr]


def test_none_found_is_an_empty_value_and_no_layer_or_no_gmina_is_missing() -> None:
    layer = _layer([_op("1", "Alfa Sp. z o.o.", (15,), ("A",))])
    empty = osd_private_facts(box(5100, 100, 5200, 200), layer)  # gmina C: no operator
    assert empty["osd_private_in_gmina"] is not None and empty["osd_private_in_gmina"].value == ""
    assert (
        empty["osd_private_110kv_in_gmina"] is not None and empty["osd_private_110kv_in_gmina"].value is False
    )
    outside = osd_private_facts(box(9000, 0, 9100, 100), layer)
    assert outside == {"osd_private_in_gmina": None, "osd_private_110kv_in_gmina": None}
    assert osd_private_facts(box(0, 0, 10, 10), None)["osd_private_in_gmina"] is None


def test_confidence_is_verified_only_when_every_operator_is_hand_checked() -> None:
    checked = _layer([_op("2", "Beta S.A.", (110,), ("A",), checked=True)])
    mixed = _layer(
        [_op("2", "Beta S.A.", (110,), ("A",), checked=True), _op("1", "Alfa Sp. z o.o.", (), ("A",))]
    )
    site = box(100, 100, 200, 200)
    assert osd_private_facts(site, checked)["osd_private_in_gmina"].confidence == "verified"  # type: ignore[union-attr]
    got = osd_private_facts(site, mixed)["osd_private_in_gmina"]
    assert got is not None and got.confidence == "estimated" and "napięcie nieznane" in got.value
    wn = _layer([_op("5", "Rokita S.A.", (), ("A",), high=True)])
    assert osd_private_facts(site, wn)["osd_private_in_gmina"].value == "Rokita S.A. (WN)"  # type: ignore[union-attr]
    assert osd_private_facts(site, wn)["osd_private_110kv_in_gmina"].value is True  # type: ignore[union-attr]


def test_the_fact_is_informational_and_reaches_the_feature_set() -> None:
    cfg = load_scoring()
    layer = _layer([_op("2", "Beta S.A.", (110,), ("A",), checked=True)])
    with_osd = build_site_features(_site(box(100, 100, 400, 400)), SiteLayers(osd_private=layer), cfg)
    without = build_site_features(_site(box(100, 100, 400, 400)), SiteLayers(), cfg)
    assert (
        with_osd.osd_private_in_gmina is not None
        and with_osd.osd_private_in_gmina.value == "Beta S.A. (110 kV)"
    )
    assert without.osd_private_in_gmina is None and without.osd_private_110kv_in_gmina is None
    assert score_site(with_osd, cfg).score == score_site(without, cfg).score


# -- the card -----------------------------------------------------------------------------------------------


def _fact(value: object, source: str = "ure_osd") -> dict[str, object]:
    return {"value": value, "source_id": source, "as_of": "2026-12-19", "confidence": "estimated"}


def _power(features: dict[str, object]):  # type: ignore[no-untyped-def]
    detail = {"score": {}, "features": features}
    return next(w for w in propose_rag(detail, PowerEvidence(), load_scoring()) if w.key == "power")


def test_the_card_names_the_operator_and_says_what_it_does_not_prove() -> None:
    power = _power(
        {"osd_private_in_gmina": _fact("Beta S.A. (15 kV)"), "osd_private_110kv_in_gmina": _fact(False)}
    )
    line = next(r for r in power.reasons if "Prywatny operator" in r.text_pl)
    assert "Beta S.A. (15 kV)" in line.text_pl and "nie mówi o wolnej mocy" in line.text_pl
    assert "110 kV" not in line.text_pl
    assert (line.source_id, line.as_of) == ("ure_osd", "2026-12-19")
    assert power.status == "yellow"  # set by the missing evidence, not by the operator


def test_a_110_kv_operator_strengthens_a_powered_brownfield() -> None:
    base = {"osd_private_in_gmina": _fact("Beta S.A. (110/6 kV)"), "osd_private_110kv_in_gmina": _fact(True)}
    plain = next(r.text_pl for r in _power(base).reasons if "Prywatny operator" in r.text_pl)
    assert "Sieć 110 kV tego operatora może być punktem przyłączenia" in plain
    brown = next(
        r.text_pl
        for r in _power({**base, "powered_brownfield": _fact(True, "osm_power")}).reasons
        if "Prywatny operator" in r.text_pl
    )
    assert "z terenem poprzemysłowym z własną stacją wzmacnia ślad" in brown


def test_no_operator_means_no_line_and_the_facts_table_lists_the_fact() -> None:
    for features in ({}, {"osd_private_in_gmina": _fact("")}):
        assert not any("Prywatny operator" in r.text_pl for r in _power(features).reasons)
    rows = {
        r.key: r for r in facts_table({"features": {"osd_private_in_gmina": _fact("Beta S.A. (110 kV)")}})
    }
    assert rows["osd_private_in_gmina"].value == "Beta S.A. (110 kV)"
    assert rows["osd_private_in_gmina"].confidence == "estimated"
    assert facts_table({"features": {}})[0].key  # the table still builds without the fact
