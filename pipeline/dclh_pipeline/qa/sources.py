"""The `sources` report: for every configured source, how fresh the version is that the search really reads.

Fetching is not publishing: `published_at` is only filled when the data itself carries a date.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Literal

from sqlalchemy import text
from sqlalchemy.orm import Session

from dclh_pipeline.config import SourcesConfig
from dclh_pipeline.job_outcome import error_code
from dclh_pipeline.qa.common import iso
from dclh_pipeline.snapshots import Snapshot, SnapshotStore
from dclh_pipeline.sources import uke

Delivery = Literal[
    "scheduled", "powiat_search", "per_site", "rcn_import", "on_demand", "by_hand", "not_built"
]


@dataclass(frozen=True)
class Role:
    category: str
    scoring: Literal["score", "exclusion", "score_and_exclusion", "context", "none"]
    delivery: Delivery
    schedule: str | None = None  # what infra/crontab really does (a test compares the two)


# Every id of config/sources.yaml, once (a test compares the two).
ROLES: dict[str, Role] = {
    "prg": Role("boundaries", "none", "scheduled", "0 8 2 * *"),
    "osm_power": Role("grid", "score", "scheduled", "0 8 * * 0"),
    "gdos": Role("nature", "score_and_exclusion", "scheduled", "0 8 2 * *"),
    "tauron": Role("published_mw", "score", "scheduled", "0 8 2 * *"),
    "energa": Role("published_mw", "score", "scheduled", "0 8 2 * *"),
    "ru_acts": Role("planning", "context", "scheduled", "0 10 * * 0"),
    "bdot10k": Role("buildings", "score", "powiat_search"),
    "ru": Role("planning", "score", "powiat_search"),
    "egib": Role("parcels", "score", "powiat_search"),
    "isok": Role("flood", "exclusion", "powiat_search"),
    "midas": Role("mining", "score_and_exclusion", "powiat_search"),
    "kimpzp": Role("planning", "score", "per_site"),
    "kiug": Role("soil", "score", "per_site"),
    "rcn": Role("prices", "context", "rcn_import", "0 10 1 * *"),
    "uldk": Role("parcels", "none", "on_demand"),
    "enea": Role("published_mw", "score", "by_hand"),
    "pse_closed": Role("grid", "score", "by_hand"),
    "pse_odb": Role("grid", "score", "by_hand"),
    "pse_avail": Role("grid", "score", "by_hand"),
    "uke": Role("fibre", "score", "by_hand"),
    "psi": Role("regional_aid", "score", "by_hand"),
    "heat": Role("heat_network", "score", "by_hand"),
    "ure_osd": Role("grid", "context", "by_hand"),
    "osm_land": Role("buildings", "none", "not_built"),
    "nid": Role("heritage", "none", "not_built"),
    "dso_portals": Role("published_mw", "none", "not_built"),
    "kowr": Role("offers", "none", "not_built"),
    "invest_offers": Role("offers", "none", "not_built"),
    "bazaoos": Role("environment", "none", "not_built"),
    "ekw": Role("ownership", "none", "not_built"),
    "bip": Role("planning", "none", "not_built"),
}
CADENCE_DAYS = {"daily": 1, "weekly": 7, "monthly": 31}
DELAYED_AFTER, STALE_AFTER = 1.25, 2.0  # times the expected cadence
STALE_RULE = (
    f"age of the version in use against the expected cadence: current up to {DELAYED_AFTER} times, "
    f"delayed up to {STALE_AFTER:g} times, stale beyond. Sources without a cadence are never stale."
)
_PARSE_ERRORS = {"ParseError", "ValueError", "KeyError", "TypeError", "JSONDecodeError", "PDFSyntaxError"}


def freshness(age: timedelta | None, cadence: str) -> str:
    days = CADENCE_DAYS.get(cadence)
    if age is None:
        return "no_data"
    if days is None or age <= timedelta(days=days * DELAYED_AFTER):
        return "current"
    return "delayed" if age <= timedelta(days=days * STALE_AFTER) else "stale"


@dataclass(frozen=True)
class Attempt:
    """What one `refresh_sources` or `refresh_plan_register` job did to one source."""

    at: datetime
    ok: bool
    rows: int | None = None
    error: str | None = None  # the exception's class, never its text


def source_attempts(jobs: Sequence[Mapping[str, Any]]) -> dict[str, list[Attempt]]:
    """Refresh jobs, oldest first -> attempts per source. A failed job names in its error which sources failed
    (`{'tauron': 'ReadTimeout: ...'}`) and which were refreshed (`refreshed: ['prg']`)."""
    out: dict[str, list[Attempt]] = {}
    for job in jobs:
        at = job["finished_at"]
        if at is None:
            continue
        if job["kind"] == "refresh_plan_register":
            ok = job["status"] == "done"
            error = None if ok else (job["error"] or "").split(":")[0]
            out.setdefault("ru_acts", []).append(Attempt(at, ok, None, error))
            continue
        for source_id, done in (job["summary"] or {}).items():
            if isinstance(done, dict) and source_id in ROLES:
                out.setdefault(source_id, []).append(Attempt(at, True, done.get("rows")))
        error_text = job["error"] or ""
        for source_id, error in re.findall(r"'([a-z0-9_]+)': [\"']([A-Za-z]+)", error_text):
            if source_id in ROLES:
                out.setdefault(source_id, []).append(Attempt(at, False, None, error))
        if refreshed := re.search(r"refreshed: \[(.*?)\]", error_text):
            for source_id in re.findall(r"'([a-z0-9_]+)'", refreshed.group(1)):
                if source_id in ROLES:
                    out.setdefault(source_id, []).append(Attempt(at, True))
    return out


def _snapshot(snap: Snapshot | None) -> dict[str, Any] | None:
    return None if snap is None else {"fetched_at": iso(snap.fetched_at), "version": snap.sha256[:12]}


def _failure_status(error: str) -> str:
    return "parse_error" if error in _PARSE_ERRORS else "fetch_error"


def _stored(
    cadence: str, history: Sequence[Snapshot], attempts: Sequence[Attempt], now: datetime, *, by_hand: bool
) -> dict[str, Any]:
    """A source kept as snapshots. The version in use is what `SnapshotStore.current` would read."""
    good = [s for s in history if s.good]
    latest = history[-1] if history else None
    used = good[-1] if good else latest
    last = attempts[-1] if attempts else None
    failed = last is not None and not last.ok and (used is None or last.at > used.fetched_at)
    age = now - used.fetched_at if used else None
    status = "manual" if by_hand and used else freshness(age, cadence)
    if failed and last is not None:
        status = _failure_status(last.error or "")
    counted = [a.rows for a in attempts if a.ok and a.rows is not None]
    moments = [a.at for a in attempts[-1:]] + [s.fetched_at for s in history[-1:]]
    return {
        "status": status,
        "last_attempt_at": iso(max(moments, default=None)),
        "last_fetched_at": iso(latest.fetched_at if latest else None),
        "last_parsed_at": iso(good[-1].fetched_at if good else None),
        "latest": _snapshot(latest),
        "latest_good": _snapshot(good[-1] if good else None),
        "version_in_use": _snapshot(used),
        "age_days": round(age.total_seconds() / 86400, 1) if age else None,
        "last_fetch_brought_the_same_file": None if latest is None else not latest.new_content,
        "older_good_version_in_use": bool(used and latest and latest.fetched_at > used.fetched_at) or failed,
        "records": counted[-1] if counted else None,
        "records_change": counted[-1] - counted[-2] if len(counted) > 1 else None,
        "last_error_code": error_code(f"{last.error}: ") if failed and last else None,
    }


_RUNS = text(
    """
    SELECT count(*) FILTER (WHERE last_ok_at IS NOT NULL) AS ok,
           count(*) FILTER (WHERE status <> 'ok') AS failing,
           max(last_attempt_at) AS attempt, max(last_ok_at) AS newest, min(last_ok_at) AS oldest
    FROM search_runs
    """
)
_JOBS = text(
    """
    SELECT kind, status, finished_at, summary, error FROM qa_jobs
    WHERE kind IN ('refresh_sources', 'refresh_plan_register', 'import_rcn', 'deepen')
    ORDER BY finished_at NULLS LAST, id
    """
)


# Older summaries say nothing about the register: not counted, rather than taken for complete.
_FULL_PLANS = text(
    """
    WITH newest AS (
        SELECT DISTINCT ON (powiat) powiat, finished_at, summary FROM qa_jobs
        WHERE kind = 'search' AND status = 'done' AND summary ? 'sites'
        ORDER BY powiat, finished_at DESC
    )
    SELECT count(*) AS complete, max(finished_at) AS newest, min(finished_at) AS oldest FROM newest
    WHERE summary->>'ru_budget_exhausted' = 'false'
      AND powiat IN (SELECT teryt FROM search_runs WHERE last_ok_at IS NOT NULL)
    """
)


def _by_powiat(cadence: str, runs: Any, now: datetime) -> dict[str, Any]:
    """Downloaded again with every powiat search, so its age differs from powiat to powiat."""
    age = now - runs.newest if runs.newest else None
    return {
        "status": "no_data" if runs.newest is None else freshness(age, cadence),
        "last_attempt_at": iso(runs.attempt),
        "last_fetched_at": iso(runs.newest),
        "last_parsed_at": iso(runs.newest),
        "powiats_with_data": runs.ok,
        "powiats_whose_last_search_failed": runs.failing,
        "oldest_powiat_at": iso(runs.oldest),
        "age_days": round((now - runs.oldest).total_seconds() / 86400, 1) if runs.oldest else None,
        "records": None,
    }


_NO_ANSWER = ("error", "unparsed")  # answer statuses of KIUG and KIMPZP that brought nothing


def fetched(source_id: str, job: Mapping[str, Any]) -> bool | None:
    """Whether this job got data from the source; None when it never asked (skipped, only queued others).

    The queue's `done` says that the job ended, not that a source answered.
    """
    if job["status"] == "failed":
        return False
    summary = job["summary"] or {}
    if source_id == "rcn":
        return True if "transactions" in summary else None
    answers = summary.get(f"{source_id}_answers") or {}
    if any(n for status, n in answers.items() if status not in _NO_ANSWER):
        return True
    return False if any(answers.values()) or summary.get("chunks_failed") else None


def _from_jobs(
    cadence: str, source_id: str, jobs: Sequence[Mapping[str, Any]], now: datetime
) -> dict[str, Any]:
    """A source asked by its own jobs, one per powiat or per batch of sites."""
    kind = "import_rcn" if source_id == "rcn" else "deepen"
    tried = [
        (j, got)
        for j in jobs
        if j["kind"] == kind and j["finished_at"] and (got := fetched(source_id, j)) is not None
    ]
    done = [j["finished_at"] for j, got in tried if got]
    age = now - done[-1] if done else None
    last, last_ok = tried[-1] if tried else (None, True)
    code = None
    if last is not None and not last_ok:
        code = error_code(last["error"] or "") if last["status"] == "failed" else "no_usable_answer"
    return {
        "status": freshness(age, cadence) if last_ok else "fetch_error",
        "last_attempt_at": iso(last["finished_at"]) if last else None,
        "last_fetched_at": iso(done[-1]) if done else None,
        "last_parsed_at": iso(done[-1]) if done else None,
        "age_days": round(age.total_seconds() / 86400, 1) if age else None,
        "records": None,
        "last_error_code": code,
    }


def _plan_register(cadence: str, runs: Any, searches: Any, now: datetime) -> dict[str, Any]:
    """Rejestr Urbanistyczny: a search is ok without it when its time budget ran out, so the search's own date
    proves nothing here. `searches` is the newest search per powiat that got every page."""
    age = now - searches.newest if searches.newest else None
    return {
        "status": freshness(age, cadence),
        "last_attempt_at": iso(runs.attempt),
        "last_fetched_at": iso(searches.newest),
        "last_parsed_at": iso(searches.newest),
        "powiats_with_data": searches.complete,
        "powiats_with_incomplete_or_unrecorded_data": runs.ok - searches.complete,
        "powiats_whose_last_search_failed": runs.failing,
        "oldest_powiat_at": iso(searches.oldest),
        "age_days": round((now - searches.oldest).total_seconds() / 86400, 1) if searches.oldest else None,
        "records": None,
    }


def sources_data(
    session: Session,
    store: SnapshotStore,
    config: SourcesConfig,
    now: datetime,
    published: Mapping[str, tuple[date | datetime | None, int]],
) -> dict[str, Any]:
    """`published`: per DSO list in use, the date the operator printed on it and its row count."""
    runs = session.execute(_RUNS).one()
    jobs = [dict(j) for j in session.execute(_JOBS).mappings()]
    attempts = source_attempts([j for j in jobs if j["kind"].startswith("refresh_")])
    dates = {**{k: v[0] for k, v in published.items()}, "uke": uke.DATA_AS_OF}
    rows = []
    for spec in config.sources:
        role = ROLES[spec.id]
        if role.delivery in ("scheduled", "by_hand"):
            found = _stored(
                spec.cadence,
                store.history(spec.id),
                attempts.get(spec.id, []),
                now,
                by_hand=role.delivery == "by_hand",
            )
            if found["records"] is None and spec.id in published:
                found["records"] = published[spec.id][1]
        elif spec.id == "ru":
            found = _plan_register(spec.cadence, runs, session.execute(_FULL_PLANS).one(), now)
        elif role.delivery == "powiat_search":
            found = _by_powiat(spec.cadence, runs, now)
        elif role.delivery in ("per_site", "rcn_import"):
            found = _from_jobs(spec.cadence, spec.id, jobs, now)
        else:
            found = {"status": "on_demand" if role.delivery == "on_demand" else "not_implemented"}
        at = dates.get(spec.id)
        if found["status"] == "no_data" and role.delivery == "by_hand":
            found["no_data_reason"] = "no file was ever imported by hand; no connector reads this source"
        in_use = found["status"] not in ("no_data", "not_implemented", "on_demand")
        rows.append(
            {
                "source_id": spec.id,
                "category": role.category,
                "scoring": role.scoring,
                "plan": spec.plan,
                "core": spec.core,
                "expected_cadence": spec.cadence,
                "delivery": role.delivery,
                "schedule_warsaw_time": role.schedule,
                "published_at": at.isoformat() if at else None,
                "published_at_reason": None
                if at
                else ("the data carries no publication date" if in_use else "no data is read from it"),
                **found,
            }
        )
    states = Counter(r["status"] for r in rows)
    return {
        "configured": len(config.sources),
        "accounted_for": len(rows),
        "by_status": dict(sorted(states.items())),
        "staleness_rule": STALE_RULE,
        "sources": rows,
    }
