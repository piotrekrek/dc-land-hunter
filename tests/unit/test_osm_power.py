"""OSM power connector on a tiny generated PBF: no network, no 2 GB extract."""

from __future__ import annotations

import shutil
from collections.abc import Callable
from pathlib import Path

import httpx
import numpy as np
import osmium
import pandas as pd
import pytest
from osmium.osm.mutable import Node, Way

from dclh_pipeline.config import load_sources
from dclh_pipeline.http import PoliteClient
from dclh_pipeline.model.capacity import build_gpz_capacity_layer
from dclh_pipeline.model.features import build_grid_index
from dclh_pipeline.model.gpz_match import gpz_candidates
from dclh_pipeline.model.grid import WAY_ID_OFFSET, SubstationClass, osm_ref, parse_osm_ref
from dclh_pipeline.snapshots import Snapshot, SnapshotStore
from dclh_pipeline.sources.osm_power import (
    OsmPowerConnector,
    _id_batches,
    _NodeLocations,
    require_free_memory,
    summarize_grid,
    to_grid,
)

ClientFactory = Callable[..., PoliteClient]


def _spec():  # type: ignore[no-untyped-def]
    return next(s for s in load_sources().sources if s.id == "osm_power")


def _write_pbf(path: Path) -> Path:
    with osmium.SimpleWriter(str(path)) as w:
        w.add_node(
            Node(
                id=1,
                location=(16.90, 52.40),
                tags={
                    "power": "substation",
                    "name": "GPZ Piaski",
                    "voltage": "110000;15000",
                    "operator": "Enea Operator",
                },
            )
        )
        for node_id, lon, lat in [(2, 16.95, 52.40), (3, 16.95, 52.45), (4, 16.90, 52.45)]:
            w.add_node(Node(id=node_id, location=(lon, lat)))
        w.add_node(Node(id=5, location=(17.0, 52.5), tags={"amenity": "cafe"}))
        w.add_way(Way(id=10, nodes=[2, 3, 4, 2], tags={"power": "substation", "name": "GPZ Żabno"}))
        w.add_way(
            Way(
                id=11,
                nodes=[2, 3],
                tags={
                    "power": "line",
                    "voltage": "110000",
                    "name": "Piaski - Żabno",
                    "ref": "110-123",
                    "operator": "Enea Operator",
                    "circuits": "2",
                    "cables": "6",
                },
            )
        )
        w.add_way(Way(id=12, nodes=[3, 4], tags={"power": "minor_line", "voltage": "15000"}))
    return path


@pytest.fixture
def pbf(tmp_path: Path) -> Path:
    return _write_pbf(tmp_path / "mini.osm.pbf")


def _snapshot(path: Path) -> Snapshot:
    return Snapshot(
        source_id="osm_power",
        fetched_at=pd.Timestamp("2026-10-11", tz="UTC").to_pydatetime(),
        sha256="0" * 64,
        path=path,
        size_bytes=path.stat().st_size,
    )


def _connector(**kwargs: object) -> OsmPowerConnector:
    kwargs.setdefault(
        "min_available_mb", 0
    )  # the memory guard must not depend on the machine running the tests
    return OsmPowerConnector(_spec(), min_substations=kwargs.pop("min_substations", 2), **kwargs)  # type: ignore[arg-type]


def test_parse_reads_substations_and_lines_and_skips_the_rest(pbf: Path) -> None:
    table = _connector().parse(_snapshot(pbf))
    assert sorted(table["kind"]) == ["line", "substation", "substation"]  # no cafe, no minor_line
    by_name = table[table["kind"] == "substation"].set_index("name")
    assert by_name.loc["GPZ Piaski", "osm_id"] == 1  # a node keeps its id
    assert by_name.loc["GPZ Żabno", "osm_id"] == WAY_ID_OFFSET + 10  # a way gets the offset
    assert by_name.loc["GPZ Piaski", "operator"] == "Enea Operator"
    assert table.crs.to_epsg() == 2180
    point = by_name.loc["GPZ Piaski", "geometry"]
    assert abs(point.x - 358_000) < 20_000 and abs(point.y - 505_000) < 20_000  # near Poznań


def test_to_grid_classifies_by_voltage_and_keeps_names(pbf: Path) -> None:
    substations, lines = to_grid(_connector().parse(_snapshot(pbf)))
    by_name = {s.name: s for s in substations}
    assert by_name["GPZ Piaski"].cls is SubstationClass.GPZ_110_SN
    assert by_name["GPZ Piaski"].voltages == (110_000, 15_000)
    assert by_name["GPZ Żabno"].cls is SubstationClass.UNKNOWN_VOLTAGE  # no voltage tag: kept, never dropped
    assert [ln.voltage for ln in lines] == [110_000]


def test_line_description_tags_reach_the_grid(pbf: Path) -> None:
    _, lines = to_grid(_connector().parse(_snapshot(pbf)))
    (line,) = lines
    assert (line.name, line.ref, line.operator, line.circuits, line.cables) == (
        "Piaski - Żabno",
        "110-123",
        "Enea Operator",
        2,
        6,
    )


def test_unreadable_count_tags_are_unknown_not_guessed() -> None:
    from dclh_pipeline.sources.osm_power import _count_tag

    assert [_count_tag(v) for v in ("2", " 6 ", "2;1", "yes", "0", "", "1000")] == [
        2,
        6,
        None,
        None,
        None,
        None,
        None,
    ]


def test_operator_reaches_the_grid_so_utility_stations_are_not_own_substations(pbf: Path) -> None:
    substations, lines = to_grid(_connector().parse(_snapshot(pbf)))
    assert {s.name: s.operator for s in substations} == {"GPZ Piaski": "Enea Operator", "GPZ Żabno": None}
    grid = build_grid_index(substations, lines)
    assert len(grid.own_hv110) == 0  # an Enea GPZ is not a factory's own substation


def test_extract_with_too_few_substations_is_rejected(pbf: Path) -> None:
    with pytest.raises(ValueError, match="expected at least 1000"):
        OsmPowerConnector(_spec(), min_available_mb=0).parse(_snapshot(pbf))


def test_substations_outside_poland_are_rejected(tmp_path: Path) -> None:
    path = tmp_path / "far.osm.pbf"
    with osmium.SimpleWriter(str(path)) as w:
        w.add_node(Node(id=1, location=(2.35, 48.85), tags={"power": "substation", "voltage": "110000"}))
    with pytest.raises(ValueError, match="outside Poland"):
        _connector(min_substations=1).parse(_snapshot(path))


def test_osm_names_feed_the_dso_matching_end_to_end(pbf: Path) -> None:
    substations, _ = to_grid(_connector().parse(_snapshot(pbf)))
    capacity = pd.DataFrame(
        {
            "dso": ["enea"],
            "gpz_name": ["Piaski"],
            "published_mw": [12.5],
            "as_of": [pd.Timestamp("2026-09-01")],
            "note": [""],
        }
    )
    layer, results = build_gpz_capacity_layer(capacity, gpz_candidates(substations))
    assert results[0].candidate_key == 1
    assert layer.items[0].mw == 12.5


def test_fetch_streams_the_extract_into_a_snapshot(
    pbf: Path, tmp_path: Path, make_client: ClientFactory
) -> None:
    body = pbf.read_bytes()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(200, content=body, headers={"content-type": "application/octet-stream"})

    store = SnapshotStore(tmp_path / "raw")
    snapshot = _connector().fetch(make_client(handler), store)
    assert snapshot.path.name.endswith(".osm.pbf")
    assert snapshot.path.read_bytes() == body
    assert len(_connector().parse(snapshot)) == 3


def test_a_cut_off_download_never_becomes_a_snapshot(
    pbf: Path, tmp_path: Path, make_client: ClientFactory
) -> None:
    body = pbf.read_bytes()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(200, content=body, headers={"content-length": str(len(body) + 500)})

    store = SnapshotStore(tmp_path / "raw")
    with pytest.raises(ValueError, match="server announced"):
        _connector().fetch(make_client(handler), store)
    assert store.latest("osm_power") is None


def test_osm_refs_round_trip_and_never_collide() -> None:
    assert osm_ref(5) == "n5"
    assert osm_ref(WAY_ID_OFFSET + 5) == "w5"
    assert parse_osm_ref("5") == parse_osm_ref("n5") == 5
    assert parse_osm_ref("W5") == WAY_ID_OFFSET + 5
    with pytest.raises(ValueError, match="not an OSM reference"):
        parse_osm_ref("r5")


def _write_many_nodes_pbf(path: Path, *, drop_node: int | None = None) -> Path:
    """5,000 unrelated nodes plus one power line through nodes 9001, 9002, 9003 (west to east)."""
    with osmium.SimpleWriter(str(path)) as w:
        for node_id in range(1, 5001):
            w.add_node(Node(id=node_id, location=(14.0 + node_id / 1000, 50.0)))
        for node_id, lon in [(9001, 17.0), (9002, 17.1), (9003, 17.2)]:
            if node_id != drop_node:
                w.add_node(Node(id=node_id, location=(lon, 52.0)))
        w.add_node(
            Node(id=9100, location=(17.0, 52.1), tags={"power": "substation", "voltage": "110000;15000"})
        )
        w.add_way(Way(id=50, nodes=[9001, 9002, 9003], tags={"power": "line", "voltage": "110000"}))
    return path


def test_only_the_nodes_that_power_ways_use_are_kept_in_memory(tmp_path: Path) -> None:
    path = _write_many_nodes_pbf(tmp_path / "many.osm.pbf")
    locations = _NodeLocations.read(str(path), np.array([9001, 9002, 9003, 9003]))
    assert list(locations.ids) == [9001, 9002, 9003]  # 5,000 other nodes were not decoded or stored


def test_line_geometry_follows_the_node_order(tmp_path: Path) -> None:
    path = _write_many_nodes_pbf(tmp_path / "many.osm.pbf")
    table = _connector(min_substations=1).parse(_snapshot(path))
    line = table[table["kind"] == "line"].geometry.iloc[0]
    xs = [x for x, _ in line.coords]
    assert xs == sorted(xs)  # west to east, as the nodes were listed
    assert len(xs) == 3
    assert table[table["kind"] == "substation"]["osm_id"].tolist() == [9100]


def test_a_way_with_a_node_missing_from_the_extract_is_skipped_not_fatal(tmp_path: Path) -> None:
    path = _write_many_nodes_pbf(tmp_path / "cut.osm.pbf", drop_node=9002)  # cut at the border
    table = _connector(min_substations=1).parse(_snapshot(path))
    assert "line" not in set(table["kind"])
    assert len(table) == 1  # the substation node is still read


def test_summary_counts_classes_names_operators_and_line_voltages(pbf: Path) -> None:
    rows = dict(summarize_grid(_connector().parse(_snapshot(pbf))))
    assert rows["substations, all"] == 2
    assert rows["  class GPZ_110_SN"] == 1
    assert rows["  class UNKNOWN_VOLTAGE"] == 1  # the outline without a voltage tag
    assert rows["GPZ 110 kV, with a name"] == 1
    assert rows["GPZ 110 kV, with an operator tag"] == 1
    assert rows["  operator is enea"] == 1
    assert rows["  operator is tauron"] == 0
    assert rows["110 kV substations with an owner that is not a DSO or PSE"] == 0
    assert rows["lines, all"] == 1
    assert rows["  voltage 110 kV band"] == 1
    assert rows["  voltage missing"] == 0


needs_osmium = pytest.mark.skipif(shutil.which("osmium") is None, reason="osmium-tool not installed")


@needs_osmium
def test_prefilter_gives_the_same_grid_as_the_full_extract(pbf: Path, tmp_path: Path) -> None:
    """The power-only cut must not change what the parser returns: same rows and the same geometries."""
    from dclh_pipeline.sources.osm_power import prefilter_power

    cut = prefilter_power(pbf, tmp_path / "power.osm.pbf")
    full = _connector().parse(_snapshot(pbf)).sort_values("osm_id").reset_index(drop=True)
    small = _connector().parse(_snapshot(cut)).sort_values("osm_id").reset_index(drop=True)
    assert list(full["osm_id"]) == list(small["osm_id"])
    assert list(full["name"]) == list(small["name"])
    assert list(full.geometry.to_wkt()) == list(small.geometry.to_wkt())
    assert cut.stat().st_size <= pbf.stat().st_size


@needs_osmium
def test_line_geometry_survives_the_cut(tmp_path: Path) -> None:
    """The nodes a power line runs through are kept by osmium, so the line is not cut short."""
    from dclh_pipeline.sources.osm_power import prefilter_power

    path = _write_many_nodes_pbf(tmp_path / "many.osm.pbf")
    cut = prefilter_power(path, tmp_path / "many.power.osm.pbf")
    full = _connector(min_substations=1).parse(_snapshot(path))
    small = _connector(min_substations=1).parse(_snapshot(cut))
    assert list(full.geometry.to_wkt()) == list(small.geometry.to_wkt())


@needs_osmium
def test_a_changed_filter_never_reuses_an_old_cut(pbf: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from dclh_pipeline.sources import osm_power

    first = osm_power._power_source(pbf)
    monkeypatch.setattr(osm_power, "POWER_FILTER", (*osm_power.POWER_FILTER, "w/power=cable"))
    second = osm_power._power_source(pbf)
    assert first != second
    assert first.exists() and second.exists()


@needs_osmium
def test_an_osmium_failure_shows_its_own_message_and_leaves_no_partial_file(tmp_path: Path) -> None:
    from dclh_pipeline.sources.osm_power import prefilter_power

    bad = tmp_path / "not-a-pbf.osm.pbf"
    bad.write_bytes(b"this is not an osm file")
    target = tmp_path / "out.osm.pbf"
    with pytest.raises(RuntimeError, match="osmium tags-filter failed"):
        prefilter_power(bad, target)
    assert not target.exists()
    assert not (tmp_path / "out.osm.pbf.tmp").exists()


def test_without_osmium_the_full_extract_is_parsed(pbf: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from dclh_pipeline.sources import osm_power

    monkeypatch.setattr(osm_power.shutil, "which", lambda _name: None)
    assert osm_power._power_source(pbf) == pbf
    assert len(_connector().parse(_snapshot(pbf))) == 3


def test_node_ids_are_batched_by_id_span() -> None:
    wanted = np.array([5, 1, 3, 3, 100, 101, 5_000, 5_001])
    batches = _id_batches(wanted, max_span=1_000)
    assert batches == [[1, 3, 5, 100, 101], [5_000, 5_001]]
    assert all(b[-1] - b[0] < 1_000 for b in batches)
    assert _id_batches(None) == [] and _id_batches(np.array([], dtype=np.int64)) == []


def test_batched_node_pass_finds_every_node_across_batches(tmp_path: Path) -> None:
    path = _write_many_nodes_pbf(tmp_path / "many.osm.pbf")
    wanted = np.array([9001, 9002, 9003])
    assert len(_id_batches(wanted, max_span=1)) == 3  # span 1: every id is its own batch, so three passes
    locations = _NodeLocations.read(str(path), wanted, max_span=1)
    assert list(locations.ids) == [9001, 9002, 9003]


def test_parse_refuses_to_start_when_memory_is_short(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("dclh_pipeline.sources.osm_power.available_memory_mb", lambda: 300)
    with pytest.raises(MemoryError, match="300 MB"):
        require_free_memory(800)
    monkeypatch.setattr("dclh_pipeline.sources.osm_power.MEMORY_WAIT_S", 0.0)
    path = _write_many_nodes_pbf(tmp_path / "many.osm.pbf")
    with pytest.raises(MemoryError):
        _connector(min_substations=1, min_available_mb=800).parse(_snapshot(path))


def test_the_guard_waits_for_memory_to_free_up(monkeypatch: pytest.MonkeyPatch) -> None:
    readings = iter([300, 500, 900])
    clock = {"now": 0.0}
    monkeypatch.setattr("dclh_pipeline.sources.osm_power.available_memory_mb", lambda: next(readings))
    monkeypatch.setattr("dclh_pipeline.sources.osm_power.time.monotonic", lambda: clock["now"])
    monkeypatch.setattr(
        "dclh_pipeline.sources.osm_power.time.sleep", lambda s: clock.update(now=clock["now"] + s)
    )
    require_free_memory(800, wait_s=600)  # the third reading is enough: no error
    assert clock["now"] == 60.0


def test_the_guard_gives_up_after_the_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = {"now": 0.0}
    monkeypatch.setattr("dclh_pipeline.sources.osm_power.available_memory_mb", lambda: 300)
    monkeypatch.setattr("dclh_pipeline.sources.osm_power.time.monotonic", lambda: clock["now"])
    monkeypatch.setattr(
        "dclh_pipeline.sources.osm_power.time.sleep", lambda s: clock.update(now=clock["now"] + s)
    )
    with pytest.raises(MemoryError, match="300 MB"):
        require_free_memory(800, wait_s=100)
    assert clock["now"] == 100.0


def test_unknown_memory_does_not_block_the_parse(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("dclh_pipeline.sources.osm_power.available_memory_mb", lambda: None)
    require_free_memory(10**9)  # no /proc/meminfo: nothing to check


def test_node_batches_split_at_the_real_span() -> None:
    from dclh_pipeline.sources import osm_power

    span = osm_power.MAX_ID_SPAN
    wanted = np.array(
        [1, span, span + 1, 3 * span]
    )  # first and last id of a batch are less than `span` apart
    assert _id_batches(wanted) == [[1, span], [span + 1], [3 * span]]


def test_a_second_parse_reads_the_kept_table_without_the_memory(
    pbf: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = _connector().parse(_snapshot(pbf))
    # Night of 09.12.2026: other processes left under 800 MB, so every search stopped at the guard.
    monkeypatch.setattr("dclh_pipeline.sources.osm_power.available_memory_mb", lambda: 300)
    monkeypatch.setattr("dclh_pipeline.sources.osm_power.MEMORY_WAIT_S", 0.0)

    def _no_read(*_args: object) -> None:
        raise AssertionError("the extract was read again")

    monkeypatch.setattr("dclh_pipeline.sources.osm_power._power_objects", _no_read)
    second = _connector(min_available_mb=800).parse(_snapshot(pbf))
    pd.testing.assert_frame_equal(pd.DataFrame(first), pd.DataFrame(second))
    assert second.crs.to_epsg() == 2180
    assert to_grid(second) == to_grid(first)


def test_a_new_parse_version_never_reuses_an_old_table(pbf: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from dclh_pipeline.sources import osm_power

    _connector().parse(_snapshot(pbf))
    monkeypatch.setattr("dclh_pipeline.sources.osm_power.PARSE_CACHE_VERSION", 99)
    calls: list[str] = []
    real = osm_power._power_objects

    def _counting(path: str):  # type: ignore[no-untyped-def]
        calls.append(path)
        return real(path)

    monkeypatch.setattr("dclh_pipeline.sources.osm_power._power_objects", _counting)
    _connector().parse(_snapshot(pbf))
    assert len(calls) == 1
    assert len(list(pbf.parent.glob("*.parsed-v*.pkl.gz"))) == 2  # one table per version


def test_each_snapshot_keeps_its_own_table(tmp_path: Path) -> None:
    a = _write_pbf(tmp_path / "a.osm.pbf")
    b = _write_pbf(tmp_path / "b.osm.pbf")
    _connector().parse(_snapshot(a))
    _connector().parse(_snapshot(b))
    names = sorted(p.name.split(".")[0] for p in tmp_path.glob("*.parsed-v*.pkl.gz"))
    assert names == ["a", "b"]
    assert not list(tmp_path.glob("*.tmp"))  # written whole, then renamed
