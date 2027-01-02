"""Load the Phase 3 grid layers (DSO capacity, PSE lists) from saved snapshots, for search and the report.

Each source uses its newest good snapshot, whichever way it got there: `dclh fetch tauron|energa` (the
connectors) or `dclh import-manual <source> <file>` (the owner's file). A source with no snapshot leaves
its layer unloaded, so its facts stay missing in the scores, never zero.

- DSO capacity (`enea`, `energa`, `tauron`) becomes one capacity layer. Tauron publishes locations; the
  others are matched to OSM GPZs by name (`data/manual/gpz_mapping.csv` wins over fuzzy matching).
- `pse_closed` and `pse_odb` name PSE stations; they are located on the named 220/400 kV nodes in OSM.
- `pse_avail` (planned stations) is typed in with coordinates by hand and used as it is.
"""

from __future__ import annotations

import csv
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path

import pandas as pd

from dclh_pipeline.config import ScoringConfig, SourcesConfig
from dclh_pipeline.model.capacity import build_gpz_capacity_layer, build_point_layer, locate_points
from dclh_pipeline.model.features import GpzCapacityLayer, PointLayer, Substation
from dclh_pipeline.model.gpz_match import MatchResult, gpz_candidates, node_candidates, station_points
from dclh_pipeline.model.grid import OPERATOR_LIST_MATCH, ClassSource, StationClass, SubstationClass
from dclh_pipeline.model.provenance import Confidence
from dclh_pipeline.settings import REPO_ROOT
from dclh_pipeline.snapshots import Snapshot, SnapshotStore
from dclh_pipeline.sources.energa import EnergaConnector
from dclh_pipeline.sources.manual import MANUAL_CAPACITY, MANUAL_POINTS, load_gpz_mapping
from dclh_pipeline.sources.tauron import TauronConnector

log = logging.getLogger(__name__)

GPZ_MAPPING = REPO_ROOT / "data" / "manual" / "gpz_mapping.csv"
STATION_CLASS_OVERRIDES = REPO_ROOT / "data" / "manual" / "station_class.csv"
DSO_SOURCES = ("enea", "energa", "tauron")


@dataclass(frozen=True)
class GridCapacity:
    capacity: GpzCapacityLayer | None = None
    pse_closed: PointLayer | None = None
    pse_odb: PointLayer | None = None
    pse_planned: PointLayer | None = None
    results: list[MatchResult] = field(default_factory=list)  # every DSO name and PSE station, for the report
    snapshots: dict[str, Snapshot] = field(default_factory=dict)  # the snapshot each loaded source came from


def _parse_capacity(source_id: str, snapshot: Snapshot, sources: SourcesConfig) -> pd.DataFrame:
    """The connector's own format (Tauron JSON, Energa PDF) or the owner's canonical CSV/XLSX."""
    spec = sources.get(source_id)
    suffix = snapshot.path.suffix.lower()
    if source_id == "tauron" and suffix == ".json":
        return TauronConnector(spec).parse(snapshot)
    if source_id == "energa" and suffix == ".pdf":
        return EnergaConnector(spec).parse(snapshot)
    return MANUAL_CAPACITY[source_id](spec, snapshot.path).parse(snapshot)


def upgrade_listed_stations(
    substations: Sequence[Substation], results: Sequence[MatchResult]
) -> list[Substation]:
    """A station that a DSO capacity list names is the operator's: class `operator_gpz`, verified.

    Only matches that found a station count (`candidate_key`; a published location has no OSM station), and
    only 110 kV/SN stations (a PSE list matched to a 220/400 kV node is not a GPZ).
    """
    listed = {r.candidate_key for r in results if r.candidate_key is not None}
    return [
        replace(
            s,
            station_class=StationClass.OPERATOR_GPZ,
            class_source=ClassSource.OPERATOR_LIST,
            class_confidence=OPERATOR_LIST_MATCH.confidence,
        )
        if s.osm_id in listed and s.cls is SubstationClass.GPZ_110_SN
        else s
        for s in substations
    ]


def load_station_class_overrides(path: Path = STATION_CLASS_OVERRIDES) -> dict[int, StationClass]:
    """OSM id -> station class from the owner's hand-kept file (`#` lines are comments). No file: none.

    For a station no tag or list settles, e.g. Enea's GPZ Rzepin: Enea publishes no list that names it.
    """
    if not path.is_file():
        return {}
    lines = [
        ln for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.startswith("#")
    ]
    return {int(row["osm_id"]): StationClass(row["station_class"].strip()) for row in csv.DictReader(lines)}


def apply_station_class_overrides(
    substations: Sequence[Substation], overrides: Mapping[int, StationClass]
) -> list[Substation]:
    """The owner's word wins over tags and lists: class from the file, source `manual`, verified.

    An id that is not among the stations is logged, not raised: a test grid or a trimmed extract lacks it.
    """
    missing = set(overrides) - {s.osm_id for s in substations}
    if missing:
        log.warning("station_class.csv: OSM ids %s are not among the loaded substations", sorted(missing))
    return [
        replace(
            s,
            station_class=overrides[s.osm_id],
            class_source=ClassSource.MANUAL,
            class_confidence=Confidence.VERIFIED,
        )
        if s.osm_id in overrides
        else s
        for s in substations
    ]


def load_grid_capacity(
    store: SnapshotStore,
    sources: SourcesConfig,
    substations: Sequence[Substation],
    cfg: ScoringConfig,
    *,
    mapping_path: Path = GPZ_MAPPING,
    editions: Mapping[str, Snapshot] | None = None,
) -> GridCapacity:
    """`editions`: an older snapshot to read for a DSO instead of its newest good one."""
    min_score = cfg.grid.gpz_match_min_score
    snapshots: dict[str, Snapshot] = {}
    tables: list[pd.DataFrame] = []
    for source_id in DSO_SOURCES:
        snapshot = (editions or {}).get(source_id) or store.latest_good(source_id)
        if snapshot is None:
            continue
        tables.append(_parse_capacity(source_id, snapshot, sources))
        snapshots[source_id] = snapshot

    results: list[MatchResult] = []
    capacity: GpzCapacityLayer | None = None
    if tables:
        manual = load_gpz_mapping(mapping_path) if mapping_path.is_file() else {}
        capacity, matched = build_gpz_capacity_layer(
            pd.concat(tables, ignore_index=True),
            gpz_candidates(substations),
            manual=manual,
            stations=station_points(substations),
            min_score=min_score,
        )
        results.extend(matched)

    nodes = node_candidates(substations)
    points: dict[str, PointLayer] = {}
    for source_id in ("pse_closed", "pse_odb", "pse_avail"):
        snapshot = store.latest_good(source_id)
        if snapshot is None:
            continue
        table = MANUAL_POINTS[source_id](sources.get(source_id), snapshot.path).parse(snapshot)
        if source_id != "pse_avail":  # planned stations are not built yet, so OSM cannot have them
            table, located = locate_points(table, source_id, nodes, min_score=min_score)
            results.extend(located)
        points[source_id] = build_point_layer(table, source_id)
        snapshots[source_id] = snapshot
    log.info("grid capacity layers loaded from %s", sorted(snapshots))
    return GridCapacity(
        capacity=capacity,
        pse_closed=points.get("pse_closed"),
        pse_odb=points.get("pse_odb"),
        pse_planned=points.get("pse_avail"),
        results=results,
        snapshots=snapshots,
    )
