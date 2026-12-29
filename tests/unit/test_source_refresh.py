"""Scheduled source refresh: a bad snapshot never becomes the one searches read, old extracts are deleted."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pandas as pd
import pytest

from dclh_pipeline import source_refresh
from dclh_pipeline.config import load_sources
from dclh_pipeline.r2 import set_mirror
from dclh_pipeline.settings import REPO_ROOT, Settings
from dclh_pipeline.snapshots import SnapshotStore
from dclh_pipeline.source_refresh import refresh_source, refresh_sources


class FakeSource:
    content = b"good"

    def __init__(self, spec: object) -> None:
        pass

    def fetch(self, client: object, store: SnapshotStore) -> Any:
        return store.save("gdos", self.content)

    def parse(self, snapshot: Any) -> pd.DataFrame:
        if snapshot.path.read_bytes() == b"bad":
            raise ValueError("not a layer")
        return pd.DataFrame({"a": [1]})


@pytest.fixture
def store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SnapshotStore:
    set_mirror(None)
    monkeypatch.setattr(source_refresh, "get_settings", lambda: Settings(data_dir=tmp_path))
    monkeypatch.setitem(source_refresh.REFRESHABLE, "gdos", FakeSource)
    monkeypatch.setattr(FakeSource, "content", b"good")
    return SnapshotStore(tmp_path / "raw")


def test_a_snapshot_that_does_not_parse_is_not_the_latest(
    store: SnapshotStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert refresh_source("gdos") == {"new_content": True, "rows": 1}
    good = store.latest("gdos")
    assert good is not None and good.good
    monkeypatch.setattr(FakeSource, "content", b"bad")
    with pytest.raises(ValueError, match="not a layer"):
        refresh_source("gdos")
    assert store.latest("gdos") == good


def test_one_failing_source_does_not_stop_the_others(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str] = []

    def one(source_id: str) -> dict[str, Any]:
        seen.append(source_id)
        if source_id == "gdos":
            raise ValueError("down")
        return {}

    monkeypatch.setattr(source_refresh, "refresh_source", one)
    with pytest.raises(RuntimeError, match=r"gdos.*down.*energa"):
        refresh_sources(["gdos", "energa"])
    assert seen == ["gdos", "energa"]
    with pytest.raises(ValueError, match="needs 'sources'"):
        refresh_sources(["enea"])
    with pytest.raises(ValueError, match="needs 'sources'"):
        refresh_sources([])


def test_a_grid_that_lost_a_tenth_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(source_refresh, "load_grid", lambda *a, **k: None)
    session = MagicMock()
    session.scalar.side_effect = [1000, 5000, 899, 5000]  # stations, lines: before, then after
    with pytest.raises(ValueError, match="899 substations"):
        source_refresh.reload_grid(session, MagicMock(), MagicMock())
    session.scalar.side_effect = [0, 0, 900, 5000]  # the first load has nothing to compare with
    assert source_refresh.reload_grid(session, MagicMock(), MagicMock()) == {
        "substations": 900,
        "lines": 5000,
    }


def test_old_objects_go_with_their_derived_files_and_the_last_good_one_stays(store: SnapshotStore) -> None:
    snaps = [store.save("osm", c, suffix=".osm.pbf") for c in (b"1", b"2", b"3", b"4")]
    store.mark_good(snaps[1])
    derived = snaps[0].path.with_name(f"{snaps[0].sha256}.power-ab12.osm.pbf")
    derived.write_bytes(b"cut")
    assert store.drop_old_objects("osm", keep=2) == 1
    assert [s.path.exists() for s in snaps] == [False, True, True, True]
    assert not derived.exists()
    assert len(store.history("osm")) == 4
    assert store.drop_old_objects("osm", keep=2) == 0


def test_the_schedule_matches_the_cadence_in_the_source_registry() -> None:
    rows = [r.split(maxsplit=5) for r in (REPO_ROOT / "infra" / "crontab").read_text().splitlines()]
    scheduled: dict[str, str] = {}
    for row in rows:
        if len(row) == 6 and "enqueue refresh_sources" in row[5]:
            _, hour, day, _, weekday = row[:5]
            assert 7 <= int(hour) < 21  # outside the search window
            cadence = "weekly" if weekday != "*" else "monthly" if day != "*" else "daily"
            payload = json.loads(row[5].split("--payload ")[1].strip("'"))
            scheduled |= dict.fromkeys(payload["sources"], cadence)
    config = load_sources()
    assert scheduled == {s: config.get(s).cadence for s in source_refresh.REFRESHABLE}


def _units(*codes: tuple[str, str]) -> Any:
    return MagicMock(all=lambda: list(codes))


def test_boundaries_with_missing_units_are_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(source_refresh, "load_admin_units", lambda *a: None)
    old = [("powiat", f"{n:04}") for n in range(100)]
    session = MagicMock()
    session.execute.side_effect = [_units(*old), _units(*old[:97])]
    with pytest.raises(ValueError, match="97 of 100 powiat"):
        source_refresh.reload_units(session, MagicMock())
    # A real change of one powiat is loaded and named.
    session.execute.side_effect = [_units(*old), _units(*old[1:], ("powiat", "9999"))]
    assert source_refresh.reload_units(session, MagicMock()) == {
        "powiats_added": ["9999"],
        "powiats_removed": ["0000"],
    }
    session.execute.side_effect = [_units(), _units(*old)]  # the first load has nothing to compare with
    assert source_refresh.reload_units(session, MagicMock())["powiats_removed"] == []
