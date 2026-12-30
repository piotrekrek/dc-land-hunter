"""Prepare the QA reports that are too heavy to make when somebody asks (job `qa_reports`, once a day).

Everything is read in one REPEATABLE READ transaction, so all reports describe the same moment and carry the
same `snapshot_id`. The files go to `data/qa/latest`; when the snapshot changes, the old ones move to
`data/qa/previous`, which is what the next reports are compared with.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from dclh_pipeline.config import load_scoring, load_sources
from dclh_pipeline.grid_capacity import GridCapacity, load_grid_capacity
from dclh_pipeline.qa.common import (
    config_version,
    envelope,
    pseudonym_key,
    qa_dir,
    qa_session,
    report_body,
    write_file,
)
from dclh_pipeline.qa.gpz import GpzCounter, gpz_data, load_stations
from dclh_pipeline.qa.powiaty import powiaty_data
from dclh_pipeline.qa.scan import by_powiat, stream_sites
from dclh_pipeline.qa.scoring import ScoringCounter, recount_lines, scoring_changes, scoring_data
from dclh_pipeline.qa.sources import sources_data
from dclh_pipeline.qa.top100 import top100_data
from dclh_pipeline.qa.verdicts import VerdictCounter
from dclh_pipeline.scoring.rating import RatingRules
from dclh_pipeline.settings import get_settings
from dclh_pipeline.snapshots import SnapshotStore

log = logging.getLogger(__name__)

REPORTS = ("sources", "powiaty", "scoring", "top100", "gpz")
STATEMENT_S = 900
OFFLINE = ("granice", "gpz_variants")  # made on an isolated copy and put in `data/qa/offline` by hand

_FINGERPRINT = text(
    """
    SELECT count(*) AS sites, count(*) FILTER (WHERE excluded) AS excluded, max(scored_at) AS newest,
           sum(round(score::numeric, 3)) AS total, count(DISTINCT powiat) AS powiats,
           sum(hashtext(concat_ws('|', site_id, verdict_built, verdict_container, verdict_pse100))::bigint)
               AS verdicts,
           (SELECT max(last_attempt_at) FROM search_runs) AS attempt,
           (SELECT max(as_of) FROM lines) AS grid,
           (SELECT version_num FROM alembic_version) AS migration
    FROM sites
    """
)


def snapshot_id(session: Session, store: SnapshotStore) -> tuple[str, Any]:
    """Same id: same sites and scores, same source versions, same rules. The time does not count."""
    row = session.execute(_FINGERPRINT).one()
    versions = {
        s.id: history[-1].sha256[:12] for s in load_sources().sources if (history := store.history(s.id))
    }
    parts = [str(v) for v in row] + [json.dumps(versions, sort_keys=True), config_version()]
    return hashlib.sha256("|".join(parts).encode()).hexdigest()[:16], row


def _read(folder: Path, name: str) -> dict[str, Any] | None:
    path = folder / f"{name}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def compared_with(folder: Path, name: str, new_id: str) -> dict[str, Any] | None:
    """The report to compare with: the newest one made from other data. Moves nothing: `latest` stays readable
    until its successor is ready (`publish`)."""
    latest = _read(folder / "latest", name)
    if latest is not None and latest["snapshot_id"] != new_id:
        return latest
    return _read(folder / "previous", name)


def publish(
    folder: Path, reports: Sequence[dict[str, Any]], previous: Mapping[str, dict[str, Any] | None]
) -> None:
    """Replace `latest` once every report is made and fits, and keep what each was compared with."""
    bodies = [(r["report"], report_body(r)) for r in reports]
    for name, body in bodies:
        if (old := previous[name]) is not None:
            write_file(folder / "previous" / f"{name}.json", report_body(old))
        write_file(folder / "latest" / f"{name}.json", body)


def _published(capacity: GridCapacity) -> dict[str, tuple[date | datetime | None, int]]:
    items = capacity.capacity.items if capacity.capacity else ()
    out: dict[str, tuple[date | datetime | None, int]] = {}
    for dso in sorted({i.source_id for i in items}):
        dates = [i.as_of for i in items if i.source_id == dso and i.as_of]
        out[dso] = (max(dates, default=None), sum(r.dso == dso for r in capacity.results))
    return out


def generate_reports() -> dict[str, Any]:
    """Make every report and return what the job stores in its summary (counts and seconds only)."""
    started, now = time.monotonic(), datetime.now(UTC)
    folder, settings = qa_dir(), get_settings()
    key, store, config = pseudonym_key(folder), SnapshotStore(settings.raw_dir), load_sources()
    data: dict[str, dict[str, Any]] = {}
    with qa_session(timeout_s=STATEMENT_S) as session:
        ident, seen = snapshot_id(session, store)
        previous = {name: compared_with(folder, name, ident) for name in REPORTS}
        rating = RatingRules.load()
        scores, gpz_sites, powiats = ScoringCounter(), GpzCounter(), by_powiat()
        why = VerdictCounter(rating)
        for row in stream_sites(session):
            scores.add(row)
            gpz_sites.add(row)
            why.add(row)
            powiats[row.powiat or ""].add(row)
        scanned = time.monotonic() - started
        stations = load_stations(session)
        capacity = load_grid_capacity(store, config, stations, load_scoring())
        data["sources"] = sources_data(session, store, config, now, _published(capacity))
        data["powiaty"] = powiaty_data(session, powiats, previous["powiaty"])
        data["scoring"] = scoring_data(scores, recount_lines(session), now)
        data["scoring"]["verdict_causes"] = why.report()
        data["top100"] = top100_data(session, key, now, previous["top100"], rating)
        data["gpz"] = gpz_data(capacity, stations, gpz_sites)
        data["gpz"]["compared_with_nearest_station_only"] = _read(folder / "offline", "gpz_variants")
    totals = data["scoring"]["totals"]
    active = totals["standard_active"]
    counts: dict[str, tuple[int, int]] = {
        "sources": (data["sources"]["configured"], data["sources"]["by_status"].get("no_data", 0)),
        "powiaty": (
            data["powiaty"]["powiats"],
            sum(r["last_full_success_at"] is None for r in data["powiaty"]["rows"]),
        ),
        "scoring": (active, data["scoring"]["scores"]["standard_active"]["missing_score"]),
        "top100": (active, data["scoring"]["scores"]["standard_active"]["missing_score"]),
        "gpz": (active, active - data["gpz"]["sites"]["with_published_mw"]["n"]),
    }
    reports = []
    for name in REPORTS:
        population, missing = counts[name]
        report = envelope(
            name,
            data[name],
            generated_at=now,
            data_as_of=seen.newest,
            snapshot_id=ident,
            population=population,
            missing=missing,
            limitations=LIMITATIONS[name],
        )
        if name == "scoring":
            report["changes_since_previous"] = scoring_changes(previous["scoring"], report)
        elif name != "sources":
            old = previous[name]
            report["previous_snapshot_id"] = old["snapshot_id"] if old else None
        reports.append(report)
    publish(folder, reports, previous)
    return {
        "reports": len(REPORTS),
        "snapshot_id": ident,
        "scan_seconds": round(scanned, 1),
        "seconds": round(time.monotonic() - started, 1),
    }


LIMITATIONS: dict[str, list[str]] = {
    "sources": [
        "A fetch date is never a publication date; published_at is null when the data carries none.",
        "Sources read with each powiat search have one age per powiat; age_days is the oldest one.",
        "records is null when no job counted them.",
    ],
    "powiaty": [
        "Jobs before 28.10.2026 are not all kept. parcels_in_seed, clusters and small_* are only recorded "
        "since 30.12.2026: null means not measured.",
        "plan_tiles counts Rejestr Urbanistyczny requests; its register itself is incomplete.",
        "layers_pct says that a value exists, not that it is right.",
    ],
    "scoring": [
        "110 kV routes are counted on a map (OpenStreetMap). Only the operator can confirm independence.",
        "Scores rest on distances and published lists, never on a confirmed connection capacity.",
        "What caps a listed verdict is worked out with today's rules from the stored features; `different` "
        "in listed_verdicts_reproduced counts the ones stored under other rules.",
    ],
    "top100": [
        "Distances and areas are rounded and sites are pseudonyms: this report does not lead to a plot.",
        "MW from land is area times density. It says nothing about the grid.",
        "previous_position is null for a site that was not in the previous list, and when there is none.",
    ],
    "gpz": [
        "A published MW is the operator's estimate for a station or a group, not a promise for a plot.",
        "Matching is redone from the stored lists and stations with today's code; the sites hold what their "
        "last search or backfill measured.",
        "compared_with_nearest_station_only is made on an isolated copy; null until somebody imports it.",
    ],
}
