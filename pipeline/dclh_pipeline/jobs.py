"""Job queue worker. The API and the scheduler insert rows into `jobs`; `dclh worker` executes them in order.

Running everything through one sequential worker means scheduled runs and "Uruchom teraz" never overlap.
"""

from __future__ import annotations

import errno
import logging
import time
from collections.abc import Callable, Collection
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from dclh_pipeline import built_up
from dclh_pipeline.check_job import run_check_job
from dclh_pipeline.config import SourceSpec, load_scoring, load_sources
from dclh_pipeline.db import session_scope
from dclh_pipeline.db.models import JobRow, PowiatPriorityRow, RunRow, SearchRunRow, SourceRow
from dclh_pipeline.deepen import run_deepen
from dclh_pipeline.discovery import discover, save_report
from dclh_pipeline.http import PoliteClient
from dclh_pipeline.plan_refresh import refresh_plan_register
from dclh_pipeline.powiat_search import (
    RU_PARTIAL_NOTE,
    WINDOW_END_HOUR,
    PowiatSearch,
    expected_seconds,
    hide_sites_outside_aoi,
    merge_priority,
    next_window_end,
    not_after_of,
    pick_powiats,
    powiat_prospects,
    powiats_from_prg,
    powiats_outside_aoi,
    queued_powiats,
    record_attempt,
    ru_partial_powiats,
    search_powiat,
    too_late_to_start,
    window_closed,
)
from dclh_pipeline.rcn_import import import_powiat
from dclh_pipeline.scoring.joined_sites import free_pieces
from dclh_pipeline.scoring.run import write_sites
from dclh_pipeline.search import SearchDeadlineError
from dclh_pipeline.settings import get_settings
from dclh_pipeline.snapshots import SnapshotStore

log = logging.getLogger(__name__)

JobHandler = Callable[[Session, dict[str, Any]], dict[str, Any]]
CHECK_INTERRUPTED_PL = "Sprawdzenie przerwane przez restart serwera. Uruchom je ponownie."
# A search that finds the host short of memory is asked again after the worker restarts lean; this many times.
MEMORY_RETRIES = 2
_restart_wanted = False  # set by a job that could not get memory, read by `work`


def sync_sources(session: Session, specs: list[SourceSpec]) -> None:
    """Make sure every configured source has a state row (snapshots and runs reference it)."""
    if not specs:
        return
    stmt = insert(SourceRow).values([{"id": s.id} for s in specs]).on_conflict_do_nothing()
    session.execute(stmt)


def _job_discover(session: Session, payload: dict[str, Any]) -> dict[str, Any]:
    settings = get_settings()
    config = load_sources()
    wanted = set(payload.get("sources") or [])
    specs = [s for s in config.sources if not wanted or s.id in wanted]
    sync_sources(session, config.sources)
    with PoliteClient(
        user_agent=settings.user_agent,
        rate_limit_per_s=config.defaults.rate_limit_per_s,
        timeout_s=config.defaults.timeout_s,
        retries=1,  # discovery reports failures; it doesn't need to push through them
    ) as client:
        report = discover(specs, client, ran_from=payload.get("ran_from", "worker"))
    json_path, _ = save_report(report, settings.data_dir / "discovery")
    checked_at = datetime.fromisoformat(report.finished_at)
    for result in report.sources:
        row = session.get(SourceRow, result.source_id)
        if row is not None:
            row.discovery_status = result.status.value
            row.discovery_checked_at = checked_at
    counts: dict[str, int] = {}
    for result in report.sources:
        counts[result.status.value] = counts.get(result.status.value, 0) + 1
    return {"report": str(json_path), "status_counts": counts}


def _job_search(session: Session, payload: dict[str, Any]) -> dict[str, Any]:
    """Search one powiat and replace its sites. A failed attempt is recorded, so the planner moves on."""
    teryt = str(payload["powiat"])
    now = datetime.now(UTC)
    if window_closed(payload, now):
        return {"powiat": teryt, "skipped": "after the night window closed"}
    if too_late_to_start(payload, now, expected_seconds(session, teryt)):
        # Not an attempt either: the powiat keeps its place and starts first thing the next night.
        return {"powiat": teryt, "skipped": "too little time left in the night window"}
    try:
        found = search_powiat(
            teryt,
            not_after=not_after_of(payload),
            neighbour_pieces=lambda area: free_pieces(session, teryt, area),
        )
    except SearchDeadlineError as exc:
        # The window closed mid-search. Nothing was written. Like a job that never started, this is not an
        # attempt: the powiat keeps its place and the planner offers it again, rather than a half-informed
        # score replacing the stored one.
        log.warning("search of powiat %s stopped: %s", teryt, exc)
        return {"powiat": teryt, "skipped": "after the night window closed", "stopped_before": exc.step}
    except MemoryError:
        # The host, not the powiat, is the problem (a long-lived worker keeps what its last search used).
        # Do not count it as an attempt: the planner would send the powiat to the back of the queue. Queue the
        # search again and have the worker restart, so the retry starts with fresh memory.
        retries = int(payload.get("memory_retries", 0))
        if retries < MEMORY_RETRIES:
            global _restart_wanted
            with session_scope() as again:
                enqueue(
                    again, "search", {**payload, "memory_retries": retries + 1}, requested_by="memory-retry"
                )
            _restart_wanted = True
            raise
        with session_scope() as attempt:
            record_attempt(attempt, teryt, ok=False, at=now, error="not enough memory after retries")
        raise
    except Exception as exc:
        if isinstance(exc, OSError) and exc.errno == errno.ENOSPC:
            # A full disk is the host's problem, like memory: not an attempt, so the powiat keeps its place.
            raise
        # The job's own session is rolled back on failure, so the attempt is recorded in a session of its own.
        with session_scope() as attempt:
            record_attempt(attempt, teryt, ok=False, at=now, error=str(exc)[:500])
        raise
    count = write_sites(
        session,
        found.result.scored,
        scored_at=found.scored_at,
        powiat=teryt,
        pieces=found.result.border_pieces,
    )
    # A search that ran out of RU budget is ok, but the planner brings the powiat back soon (`pick_powiats`).
    ru_note = f"{RU_PARTIAL_NOTE}: {found.ru.get('reason')}" if found.ru.get("exhausted") else None
    record_attempt(
        session, teryt, ok=True, at=now, sites=count, seconds=round(found.seconds, 1), error=ru_note
    )
    return search_summary(found, count)


def search_summary(found: PowiatSearch, sites: int) -> dict[str, Any]:
    """What a search run keeps in `runs.summary`: the funnel, the time per step and the cache use.

    The time per step shows where a slow night went (parcel download or scoring) after Docker dropped the log.
    """
    report = found.result.report
    return {
        "powiat": found.teryt,
        "name": found.name,
        "sites": sites,
        "scored": report.scored,
        "excluded": report.excluded,
        "parcels_fetched": report.parcels_fetched,
        # Since 30.12.2026; older runs lack them, which is "not measured", not zero.
        "parcels_in_seed": report.parcels_in_seed,
        "parcels_below_min": report.parcels_below_min,
        "clusters": report.clusters,
        "clusters_below_min_area": report.clusters_below_min_area,
        "clusters_cut_free": report.clusters_cut_free,
        "small_candidates": report.small_candidates,
        "small_kept": report.small_kept,
        "joined_sites": sum(1 for s in found.result.scored if s.powiats),
        "tiles": report.tiles,
        "seconds": round(found.seconds, 1),
        "step_seconds": {step: round(sec, 1) for step, sec in report.seconds.items()},
        "cache": {"hits": found.cache_hits, "misses": found.cache_misses},
        "ru_budget_exhausted": bool(found.ru.get("exhausted", False)),
        "ru": found.ru,
    }


def deepen_queued(session: Session) -> bool:
    """True when a planner `deepen` job for the whole AOI is pending or running (a night that overran)."""
    return (
        session.scalar(
            select(JobRow.id)
            .where(
                JobRow.kind == "deepen",
                JobRow.status.in_(("pending", "running")),
                JobRow.payload["all"].as_boolean().is_(True),
            )
            .limit(1)
        )
        is not None
    )


def _job_plan_searches(session: Session, payload: dict[str, Any]) -> dict[str, Any]:
    """Queue the powiats attempted longest ago, each with a deadline at the end of the night window."""
    limit = int(payload.get("limit", 8))
    now = datetime.now(UTC)
    deadline = next_window_end(now, hour=int(payload.get("window_end_hour", WINDOW_END_HOUR)))
    snapshot = SnapshotStore(get_settings().raw_dir).current("prg")
    if snapshot is None:
        raise ValueError("no saved snapshot of 'prg'; run `dclh fetch prg` first (it lists the powiats)")
    saved = session.scalars(
        select(PowiatPriorityRow.teryt).order_by(PowiatPriorityRow.added_at, PowiatPriorityRow.teryt)
    )
    priority = merge_priority(payload.get("priority", []), list(saved))
    busy = queued_powiats(session)
    outside = powiats_outside_aoi(session)  # also drops outside powiats that were put on the priority list
    # Sites found there earlier (or un-hidden by a full rescore) leave the lists; most nights: nothing to do.
    try:
        with session.begin_nested():
            hidden: int | None = hide_sites_outside_aoi(session, outside)
    except OperationalError as exc:  # a lock fight with a backfill must not cost the night's searches
        log.warning("sites outside the AOI not hidden this time: %s", exc.orig or exc)
        hidden = None
    # Confirmed "Teren zabudowany" reports: normally in line already; catches a decision made during a search.
    try:
        with session.begin_nested():
            built_up_changed: int | None = built_up.sync(session, skip_locked=True)
    except OperationalError as exc:
        log.warning("confirmed built-up sites not synced this time: %s", exc.orig or exc)
        built_up_changed = None
    teryts = [t for t in powiats_from_prg(snapshot) if t not in busy and t not in outside]
    runs = list(session.scalars(select(SearchRunRow)))
    last = {row.teryt: row.last_attempt_at for row in runs}
    searched_ok = {row.teryt for row in runs if row.last_ok_at is not None}
    partial = ru_partial_powiats((row.teryt, row.error) for row in runs)
    chosen = pick_powiats(
        teryts,
        last,
        limit,
        priority=priority,
        searched_ok=searched_ok,
        ru_partial=partial,
        prospect=powiat_prospects(session),
    )
    # Deferred sampling: level 2 (KIUG, KIMPZP) for the qualifying sites, highest score first. It is queued
    # before the searches, in its own slot: behind them it got no time (21/22.12.2026). One at a time.
    deepen_job = None
    cfg = load_scoring()
    if cfg.search.sampling == "deferred" and not deepen_queued(session):
        slot_end = min(now + timedelta(hours=cfg.funnel.night_hours), deadline)
        deepen_job = enqueue(
            session, "deepen", {"all": True, "not_after": slot_end.isoformat()}, requested_by="planner"
        ).id
    for teryt in chosen:
        enqueue(
            session, "search", {"powiat": teryt, "not_after": deadline.isoformat()}, requested_by="planner"
        )
    return {
        "queued": chosen,
        "not_after": deadline.isoformat(),
        "already_queued": sorted(busy),
        "hidden_outside_aoi": hidden,
        "built_up_synced": built_up_changed,
        "deepen_job": deepen_job,
    }


def _job_import_rcn(session: Session, payload: dict[str, Any]) -> dict[str, Any]:
    """Import the RCN transactions of one powiat (`{"powiat": "0805"}`), or queue one import per powiat of the
    AOI (`{"all": true}`, what the monthly crontab entry sends), so one slow powiat never blocks the rest."""
    if payload.get("powiat"):
        return import_powiat(session, str(payload["powiat"]))
    if not payload.get("all"):
        raise ValueError("import_rcn needs a 'powiat' or 'all': true")
    outside = powiats_outside_aoi(session)
    busy = {
        str(p.get("powiat"))
        for p in session.scalars(
            select(JobRow.payload).where(
                JobRow.kind == "import_rcn", JobRow.status.in_(("pending", "running"))
            )
        )
    }
    teryts = [
        str(t)
        for t in session.scalars(text("SELECT teryt FROM admin_units WHERE level = 'powiat' ORDER BY teryt"))
    ]
    chosen = [t for t in teryts if t not in outside and t not in busy]
    for teryt in chosen:
        enqueue(session, "import_rcn", {"powiat": teryt}, requested_by="scheduler")
    return {"queued": len(chosen), "already_queued": sorted(busy)}


def _job_refresh_plan_register(session: Session, payload: dict[str, Any]) -> dict[str, Any]:
    """Weekly: refetch the register's plan acts and redo the verdicts (a gmina may have adopted a plan)."""
    return refresh_plan_register()


def _job_refresh_sources(session: Session, payload: dict[str, Any]) -> dict[str, Any]:
    """Fetch the saved sources again (`{"sources": ["osm_power"]}`); it uses sessions of its own."""
    from dclh_pipeline.source_refresh import refresh_sources

    return refresh_sources([str(s) for s in payload.get("sources", [])])


def _job_deepen(session: Session, payload: dict[str, Any]) -> dict[str, Any]:
    """Level 2 of the search funnel for stored sites (`deepen.py`); it uses sessions of its own."""
    return run_deepen(payload)


def _job_qa_reports(session: Session, payload: dict[str, Any]) -> dict[str, Any]:
    """Prepare the QA reports (docs/QA_REPORTS.md). Reads as the `dclh_qa` role and writes files only."""
    from dclh_pipeline.qa.generate import generate_reports

    return generate_reports()


# The same work for sites a person asked about: its own kind, so the check worker takes it and it does not
# wait behind the nightly searches (infra/docker-compose.yml).
DEEPEN_SITE = "deepen_site"


HANDLERS: dict[str, JobHandler] = {
    "check_parcel": run_check_job,
    "discover": _job_discover,
    "search": _job_search,
    "plan_searches": _job_plan_searches,
    "deepen": _job_deepen,
    DEEPEN_SITE: _job_deepen,
    "import_rcn": _job_import_rcn,
    "refresh_plan_register": _job_refresh_plan_register,
    "refresh_sources": _job_refresh_sources,
    "qa_reports": _job_qa_reports,
}


def enqueue(
    session: Session, kind: str, payload: dict[str, Any] | None = None, requested_by: str | None = None
) -> JobRow:
    if kind not in HANDLERS:
        raise ValueError(f"unknown job kind {kind!r}; known: {sorted(HANDLERS)}")
    job = JobRow(kind=kind, payload=payload or {}, requested_by=requested_by)
    session.add(job)
    session.flush()
    return job


def _kind_filter(kinds: Collection[str] | None, exclude: Collection[str]) -> list[ColumnElement[bool]]:
    """Conditions on `JobRow.kind`: only `kinds` when given, never `exclude`; none means every kind."""
    conditions: list[ColumnElement[bool]] = []
    if kinds is not None:
        conditions.append(JobRow.kind.in_(tuple(kinds)))
    if exclude:
        conditions.append(JobRow.kind.not_in(tuple(exclude)))
    return conditions


def claim_next(
    session: Session, kinds: Collection[str] | None = None, exclude: Collection[str] = ()
) -> JobRow | None:
    """Claim the oldest pending job, optionally only of some kinds (a worker that serves one kind).

    Jobs with a night deadline (`not_after`: the planner's searches and deepening) come after all others, so a
    search asked for by a person waits for the running job only, not for the rest of the night's list."""
    job = session.scalars(
        select(JobRow)
        .where(JobRow.status == "pending", *_kind_filter(kinds, exclude))
        .order_by(JobRow.payload["not_after"].as_string().is_not(None), JobRow.created_at, JobRow.id)
        .limit(1)
        .with_for_update(skip_locked=True)
    ).first()
    if job is not None:
        job.status = "running"
        job.started_at = datetime.now(UTC)
    return job


def fail_interrupted(
    session: Session, kinds: Collection[str] | None = None, exclude: Collection[str] = ()
) -> int:
    """Mark jobs left 'running' by a dead worker as failed, and close their runs. Returns how many.

    Call this only at worker start-up. With several workers, pass the kinds this worker serves (the same
    `kinds` and `exclude` as for `claim_next`): another worker's running job is alive, not interrupted.
    Without arguments every running job counts, as when there is one worker.
    """
    now = datetime.now(UTC)
    error = "interrupted: worker stopped before the job finished"
    stale = session.scalars(
        select(JobRow).where(JobRow.status == "running", *_kind_filter(kinds, exclude))
    ).all()
    for job in stale:
        job.status, job.error, job.finished_at = "failed", error, now
        if job.kind == "check_parcel":
            # The page polls the check, not the job: without this it would show "running" for ever.
            session.execute(
                text(
                    "UPDATE parcel_checks SET status = 'failed', finished_at = :now, error = :error "
                    "WHERE job_id = :job AND status IN ('pending', 'running')"
                ),
                {"now": now, "job": job.id, "error": CHECK_INTERRUPTED_PL},
            )
        run_row = session.get(RunRow, job.run_id) if job.run_id is not None else None
        if run_row is not None and run_row.status == "running":
            run_row.status, run_row.finished_at = "failed", now
            run_row.summary = {"error": error}
    # A run can also be left open when the worker died before the job row pointed at it (same kind).
    for run_row in session.scalars(select(RunRow).where(RunRow.status == "running")):
        if not _run_in_scope(run_row.kind, kinds, exclude):
            continue
        run_row.status, run_row.finished_at = "failed", now
        run_row.summary = {"error": error}
    return len(stale)


def _run_in_scope(kind: str, kinds: Collection[str] | None, exclude: Collection[str]) -> bool:
    return (kinds is None or kind in kinds) and kind not in exclude


def execute(job_id: int) -> None:
    with session_scope() as session:
        job = session.get(JobRow, job_id)
        if job is None:
            return
        run = RunRow(kind=job.kind, status="running")
        session.add(run)
        session.flush()
        job.run_id = run.id
        kind, payload = job.kind, dict(job.payload)
    try:
        with session_scope() as session:
            summary = HANDLERS[kind](session, payload)
        status, error = "done", None
    except Exception as exc:
        log.exception("job %s failed", job_id)
        summary, status, error = {}, "failed", f"{type(exc).__name__}: {exc}"
    with session_scope() as session:
        job = session.get(JobRow, job_id)
        run_row = session.get(RunRow, run.id)
        now = datetime.now(UTC)
        if job is not None:
            job.status, job.error, job.finished_at = status, error, now
        if run_row is not None:
            run_row.status = "ok" if status == "done" else "failed"
            run_row.finished_at = now
            run_row.summary = summary | ({"error": error} if error else {})


def work(
    *,
    once: bool = False,
    interval_s: float = 10.0,
    kinds: Collection[str] | None = None,
    exclude: Collection[str] = (),
    on_idle: Callable[[float], None] | None = None,
    exit_after_idle_s: float | None = None,
) -> int:
    """Poll for jobs. Returns the number of jobs executed (useful with once=True).

    `kinds` and `exclude` split the queue between workers (the check worker serves only `check_parcel`);
    with neither, the worker takes every kind. `on_idle` is called after every empty poll with the seconds
    since the last job (or the start): the check worker uses it to release memory it does not need.

    `exit_after_idle_s` ends the loop once the worker has run a job and then sat idle that long. A long-lived
    Python process keeps the memory a job used, and on a small host that starves the next job (the OSM parse
    refuses to start below 800 MB free); the container restarts and starts lean. A worker that has run nothing
    keeps waiting: restarting it would free nothing.
    """
    global _restart_wanted
    executed = 0
    _restart_wanted = False
    with session_scope() as session:
        interrupted = fail_interrupted(session, kinds, exclude)
    if interrupted:
        log.warning("marked %d interrupted job(s) as failed", interrupted)
    idle_since = time.monotonic()
    while True:
        with session_scope() as session:
            job = claim_next(session, kinds, exclude)
            job_id = job.id if job else None
        if job_id is not None:
            log.info("running job %s", job_id)
            execute(job_id)
            executed += 1
            idle_since = time.monotonic()
            if _restart_wanted and exit_after_idle_s is not None:
                log.warning("a job ran out of memory: exiting so the container restarts with fresh memory")
                return executed
            continue
        idle = time.monotonic() - idle_since
        if on_idle is not None:
            on_idle(idle)
        if once:
            return executed
        if exit_after_idle_s is not None and executed > 0 and idle >= exit_after_idle_s:
            log.info(
                "idle for %.0f s after %d job(s): exiting so the container restarts with fresh memory",
                idle,
                executed,
            )
            return executed
        time.sleep(interval_s)
