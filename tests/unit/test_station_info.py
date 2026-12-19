"""PSE station information (PLAN.md R4): wind and PV MW nearby, the owner's notes, the Choczewo line."""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import geopandas as gpd
import pandas as pd
import pytest
from shapely.geometry import Point
from typer.testing import CliRunner

from dclh_pipeline import cli
from dclh_pipeline.config import SourceSpec, load_scoring
from dclh_pipeline.rtb import PowerEvidence, propose_rag
from dclh_pipeline.settings import Settings
from dclh_pipeline.snapshots import Snapshot
from dclh_pipeline.sources.manual import ManualStationNotes
from dclh_pipeline.station_info import station_res
from tests.unit.test_rtb import clean_detail

CFG = load_scoring()
WAY = 1_000_000_000_000


def _objects() -> gpd.GeoDataFrame:
    """Around station A (0, 0): 3 turbines (2 MW each, one 29 km away, one 31 km away), a 40 MW PV plant 10 km
    away with 5 generators of 5 MW inside it (same capacity, counted once) and rooftop PV under 0.1 MW."""
    rows = [
        ("generator", "wind", 2.0, Point(1_000, 0)),
        ("generator", "wind", 2.0, Point(29_000, 0)),
        ("generator", "wind", 2.0, Point(31_000, 0)),
        ("plant", "solar", 40.0, Point(0, 10_000)),
        *[("generator", "solar", 5.0, Point(0, 10_000 + 100 * i)) for i in range(5)],
        ("generator", "solar", 0.05, Point(500, 500)),
        ("generator", "wind", 2.0, Point(100_000, 0)),  # only near station B
    ]
    frame = pd.DataFrame(rows, columns=["power", "source", "mw", "geom"])
    return gpd.GeoDataFrame(frame.drop(columns="geom"), geometry=list(frame["geom"]), crs="EPSG:2180")


def _stations() -> gpd.GeoDataFrame:
    return gpd.GeoDataFrame({"osm_id": [11, 22]}, geometry=[Point(0, 0), Point(100_000, 0)], crs="EPSG:2180")


def test_res_mw_within_the_radius_of_two_stations() -> None:
    a, b = station_res(_objects(), _stations(), 30.0)
    assert (a.station_id, b.station_id) == (11, 22)
    # A: turbines at 1 and 29 km; the plant (40 MW) beats its 25 MW of generators; rooftop PV and the 31 km turbine out.
    assert (a.wind_mw, a.wind_objects) == (4.0, 2)
    assert (a.solar_mw, a.solar_objects) == (
        40.0,
        6 - 0,
    )  # 5 generators + the plant; the rooftop one is dropped
    assert (b.wind_mw, b.solar_mw, b.solar_objects) == (2.0, 0.0, 0)
    wide = station_res(_objects(), _stations(), 35.0)[0]
    assert wide.wind_mw == 6.0  # the radius is configurable


def test_the_default_radius_comes_from_the_config() -> None:
    assert CFG.stations.res_km == 30 and CFG.stations.verified is False


def _write(path: Path, body: str) -> Path:
    path.write_text("osm_id,name,modernised_year,sections,note,date,source\n" + body, encoding="utf-8")
    return path


def _parse(path: Path) -> pd.DataFrame:
    spec = SourceSpec(id="pse_station_notes", name="n", used_for="u", plan="manual", cadence="none")
    snap = Snapshot(
        source_id=spec.id,
        fetched_at=datetime.now(UTC),
        sha256="",
        path=path,
        size_bytes=path.stat().st_size,
    )
    return ManualStationNotes(spec, path).parse(snap)


def test_the_committed_template_is_empty_and_valid() -> None:
    template = Path(__file__).parents[2] / "data" / "manual" / "pse_stations_notes.csv"
    assert len(_parse(template)) == 0


def test_notes_are_parsed_and_bad_rows_name_their_line(tmp_path: Path) -> None:
    good = _write(
        tmp_path / "n.csv",
        "w123,Choczewo,2026,2 sekcje 400 kV,Nowa stacja,2026-12-01,PSE\n456,,,,,,\n,,,,,,\n",
    )
    table = _parse(good)
    assert list(table["osm_id"]) == [WAY + 123, 456]
    first = table.iloc[0]
    assert (first["modernised_year"], first["sections"], first["date"]) == (
        2026,
        "2 sekcje 400 kV",
        date(2026, 12, 1),
    )
    assert pd.isna(table.iloc[1]["note"])
    with pytest.raises(ValueError, match=r"row 2.*not a year"):
        _parse(_write(tmp_path / "y.csv", "1,A,rok,,,,\n"))
    with pytest.raises(ValueError, match=r"row 3.*listed twice"):
        _parse(_write(tmp_path / "d.csv", "1,A,,,,,\nn1,B,,,,,\n"))
    with pytest.raises(ValueError, match=r"row 2.*OSM reference"):
        _parse(_write(tmp_path / "o.csv", "abc,A,,,,,\n"))
    with pytest.raises(ValueError, match="YYYY-MM-DD"):
        _parse(_write(tmp_path / "t.csv", "1,A,,,,01.12.2026,\n"))


def test_import_manual_stores_the_notes_in_the_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = Settings(data_dir=tmp_path / "data")
    monkeypatch.setattr(cli, "get_settings", lambda: settings)
    stored: list[pd.DataFrame] = []
    monkeypatch.setattr("dclh_pipeline.station_info.store_station_notes", lambda _s, t: stored.append(t))
    monkeypatch.setattr("dclh_pipeline.db.session_scope", _fake_scope)
    file = _write(tmp_path / "notes.csv", "w9,Stacja,2020,,Uwaga,2026-12-01,PSE\n")
    result = CliRunner().invoke(cli.app, ["import-manual", "pse_station_notes", str(file)])
    assert result.exit_code == 0, result.output
    assert len(stored) == 1 and list(stored[0]["osm_id"]) == [WAY + 9]
    bad = _write(tmp_path / "bad.csv", "1,A,1500,,,,\n")
    assert CliRunner().invoke(cli.app, ["import-manual", "pse_station_notes", str(bad)]).exit_code != 0
    assert len(stored) == 1  # a rejected file reaches no table


class _Scope:
    def __enter__(self) -> None:
        return None

    def __exit__(self, *_: Any) -> None:
        return None


def _fake_scope() -> _Scope:
    return _Scope()


def test_choczewo_line_in_the_power_note_only_when_the_caller_found_the_site_near() -> None:
    def power_text(km: float | None) -> str:
        streams = propose_rag(clean_detail(), PowerEvidence(level="rumour"), CFG, choczewo_km=km)
        return " ".join(r.text_pl for r in next(w for w in streams if w.key == "power").reasons)

    near = power_text(42.4)
    assert "Rejon Choczewa: nowa stacja 400 kV PSE (42 km od lokalizacji), kolejka odbiorców w ODB" in near
    assert "Choczewa" not in power_text(None)
    # A note only: the power status is the same with and without it.
    with_note = next(
        w
        for w in propose_rag(clean_detail(), PowerEvidence(level="rumour"), CFG, choczewo_km=10)
        if w.key == "power"
    )
    without = next(
        w for w in propose_rag(clean_detail(), PowerEvidence(level="rumour"), CFG) if w.key == "power"
    )
    assert with_note.status == without.status
    assert CFG.rtb.choczewo_km == 60 and CFG.rtb.choczewo_voivodeship_teryt == "22"
