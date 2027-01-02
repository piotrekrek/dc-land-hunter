"""`dclh backfill-gpz` against a real PostGIS database: names the station, never touches MW or score."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from shapely.affinity import translate
from sqlalchemy import text

from dclh_pipeline import gpz_backfill
from dclh_pipeline.db import session_scope
from dclh_pipeline.gpz_backfill import backfill_gpz
from dclh_pipeline.model.features import GpzCapacityItem, GpzCapacityLayer
from dclh_pipeline.model.provenance import Confidence
from dclh_pipeline.scoring.run import score_candidates, write_sites
from dclh_pipeline.snapshots import Snapshot, SnapshotStore
from tests.unit.test_backfill_db import AS_OF
from tests.unit.test_scoring_run import CFG, layers, parcel_sites

KEY = ("energa", AS_OF.isoformat())
pytestmark = [pytest.mark.db, pytest.mark.usefixtures("migrated_db")]


@pytest.fixture
def stored(monkeypatch: pytest.MonkeyPatch) -> Iterator[GpzCapacityLayer]:
    """Searched sites that hold a published MW but, like older ones, not whose it is."""
    sites = parcel_sites()
    at = sites[0].geom.centroid
    layer = GpzCapacityLayer.build(
        [GpzCapacityItem(at, "energa", "Dolina", 12.0, AS_OF, Confidence.ESTIMATED, group="Wschód")]
    )
    full = layers()
    full = full.__class__(**{**full.__dict__, "capacity": layer})
    monkeypatch.setattr(gpz_backfill, "load_layers", lambda: (full.grid, {KEY: layer}))
    with session_scope() as session:
        session.execute(text("DELETE FROM sites"))
        write_sites(session, score_candidates(sites, full, CFG), scored_at=AS_OF, powiat="1421")
        session.execute(text("UPDATE sites SET detail = detail #- '{features,published_gpz}'"))
    yield layer
    with session_scope() as session:
        session.execute(text("DELETE FROM sites"))


def _rows() -> list[tuple[object, ...]]:
    with session_scope() as session:
        return [
            tuple(r)
            for r in session.execute(
                text(
                    "SELECT site_id, score, excluded, profiles::text, "
                    "detail #- '{features,published_gpz}' FROM sites ORDER BY site_id"
                )
            )
        ]


def _named() -> int:
    with session_scope() as session:
        sql = "SELECT count(*) FROM sites WHERE detail #>> '{features,published_gpz,value,label}' = 'GPZ Dolina'"
        return int(session.execute(text(sql)).scalar_one())


def test_the_station_is_added_and_nothing_else_changes(stored: GpzCapacityLayer) -> None:
    before = _rows()
    dry = backfill_gpz(dry_run=True)
    assert dry.written == dry.with_mw > 0
    assert _named() == 0
    assert backfill_gpz(dry_run=False).written == dry.written
    assert _named() == dry.written
    assert _rows() == before
    assert backfill_gpz(dry_run=False).written == 0


@pytest.mark.parametrize(
    ("field", "other"), [("source_id", '"tauron"'), ("as_of", '"2025-01-01T00:00:00+00:00"')]
)
def test_the_same_mw_from_another_operator_or_publication_proves_nothing(
    stored: GpzCapacityLayer, field: str, other: str
) -> None:
    with session_scope() as session:
        session.execute(
            text(
                "UPDATE sites SET detail = jsonb_set(detail, "
                "ARRAY['features', 'published_gpz_headroom_mw', :f], CAST(:v AS jsonb))"
            ),
            {"f": field, "v": other},
        )
    st = backfill_gpz(dry_run=False)
    assert (st.written, st.no_edition) == (0, st.sites)
    assert _named() == 0


def test_an_older_mw_is_compared_with_its_own_edition(
    stored: GpzCapacityLayer, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A refresh brings a new edition with another MW; the sites still hold the old one."""
    newer = AS_OF.replace(year=AS_OF.year + 1)
    fresh = GpzCapacityLayer.build([replace(stored.items[0], mw=45.0, as_of=newer)])
    editions = {KEY: stored, ("energa", newer.isoformat()): fresh}
    monkeypatch.setattr(gpz_backfill, "load_layers", lambda: (layers().grid, editions))
    st = backfill_gpz(dry_run=False)
    assert st.written == st.agree == st.with_mw == _named() > 0


def test_every_date_of_the_saved_lists_is_an_edition(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The same file fetched on two days, and one file with two dates in its rows."""
    store = SnapshotStore(tmp_path)
    days = [AS_OF, AS_OF + timedelta(days=75)]
    for day in days:
        store.mark_good(store.save("tauron", b"same", fetched_at=day))
    store.mark_good(store.save("energa", b"typed in", fetched_at=days[1]))

    def capacity(*_: object, editions: dict[str, Snapshot]) -> SimpleNamespace:
        ((source_id, snapshot),) = editions.items()
        dates = [snapshot.fetched_at] if source_id == "tauron" else days
        at = parcel_sites()[0].geom.centroid
        items = [GpzCapacityItem(at, source_id, f"GPZ {d}", 5.0, d, Confidence.ESTIMATED) for d in dates]
        return SimpleNamespace(capacity=GpzCapacityLayer.build(items))

    monkeypatch.setattr(gpz_backfill, "get_settings", lambda: SimpleNamespace(raw_dir=tmp_path))
    monkeypatch.setattr(
        gpz_backfill, "load_static_layers", lambda *_: SimpleNamespace(grid=None, osm_snapshot=None)
    )
    monkeypatch.setattr(gpz_backfill.OsmPowerConnector, "parse", lambda *_: None)
    monkeypatch.setattr(gpz_backfill, "to_grid", lambda _: ([], []))
    monkeypatch.setattr(gpz_backfill, "load_grid_capacity", capacity)
    _, editions = gpz_backfill.load_layers()
    assert set(editions) == {(s, d.isoformat()) for s in ("tauron", "energa") for d in days}


def test_a_site_whose_mw_would_change_is_counted_and_left_alone(stored: GpzCapacityLayer) -> None:
    with session_scope() as session:
        session.execute(
            text(
                "UPDATE sites SET detail = jsonb_set(detail, '{features,published_gpz_headroom_mw,value}', '99')"
            )
        )
    st = backfill_gpz(dry_run=False)
    assert (st.written, st.mw_differs) == (0, st.sites)
    assert _named() == 0


@pytest.mark.parametrize(
    ("operator", "mw", "group", "undecided", "in_group"),
    [
        ("energa", 12.0, "Wschód", True, True),
        ("energa", 12.0, "Zachód", True, False),
        ("energa", 13.0, "Wschód", False, False),
        ("tauron", 12.0, None, False, False),
    ],
)
def test_a_second_station_with_the_same_mw_leaves_the_name_open(
    stored: GpzCapacityLayer,
    monkeypatch: pytest.MonkeyPatch,
    operator: str,
    mw: float,
    group: str | None,
    undecided: bool,
    in_group: bool,
) -> None:
    first = stored.items[0]
    second = GpzCapacityItem(
        translate(first.geom, 3000), operator, "Górka", mw, AS_OF, Confidence.ESTIMATED, group=group
    )
    layer = GpzCapacityLayer.build([first, second])
    monkeypatch.setattr(gpz_backfill, "load_layers", lambda: (layers().grid, {KEY: layer}))
    st = backfill_gpz(dry_run=False)
    assert st.with_mw == st.agree + st.undecided + st.mw_differs == st.sites
    assert (st.undecided, st.undecided_group) == (undecided * st.sites, in_group * st.sites)
    assert st.written == _named() == st.agree
