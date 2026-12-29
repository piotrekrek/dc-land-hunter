"""The quick QA answers, made when asked: `jobs`, `version`, `resources`.

The last two need facts of the host. `scripts/dclh_qa.sh` collects them as `key=value` lines and pipes them
in; only the keys named here are read, everything else on stdin is ignored.
"""

from __future__ import annotations

import csv
import re
from collections.abc import Iterable
from datetime import UTC, datetime, time, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import text

from dclh_pipeline.job_outcome import job_outcome
from dclh_pipeline.powiat_search import WARSAW, WINDOW_END_HOUR, WINDOW_START_HOUR
from dclh_pipeline.qa.common import application_commit, config_version, envelope, iso, qa_dir, qa_session

RECENT_JOBS = 60
LONGEST_JOBS = 10
LONGEST_DAYS = 14
UPLOADS = ("ok", "failed", "not_configured")  # anything else is unknown (null)
QUERY_S = 5
APP_SERVICES = ("api", "worker", "check-worker", "scheduler", "web")
SAMPLES_FILE = "host_samples.csv"  # written by infra/host_sample.sh every 10 minutes

_JOBS = """
    SELECT id, kind, powiat, status, created_at, started_at, finished_at, summary, error,
           extract(epoch FROM finished_at - started_at) AS seconds
    FROM qa_jobs
"""


def _job(row: dict[str, Any]) -> dict[str, Any]:
    did = job_outcome(row["kind"], row["status"], row["summary"], row["error"])
    return {
        "id": row["id"],
        "kind": row["kind"],
        "powiat": row["powiat"],
        "status": row["status"],
        "outcome": did.outcome,
        "skipped": did.outcome == "skipped",
        "stopped_before": did.stopped_before,
        "reason_code": did.reason_code,
        "processed_count": did.processed,
        "created_at": iso(row["created_at"]),
        "started_at": iso(row["started_at"]),
        "finished_at": iso(row["finished_at"]),
        "duration_s": None if row["seconds"] is None else round(float(row["seconds"]), 1),
    }


def jobs_report() -> dict[str, Any]:
    now = datetime.now(UTC)
    with qa_session(timeout_s=QUERY_S) as session:
        rows = session.execute(text(f"{_JOBS} ORDER BY id DESC LIMIT :n"), {"n": RECENT_JOBS}).mappings()
        jobs = [_job(dict(r)) for r in rows]
    return envelope(
        "jobs",
        {"jobs": jobs},
        generated_at=now,
        data_as_of=now,
        snapshot_id=None,
        population=len(jobs),
        missing=0,
        limitations=[
            f"the {RECENT_JOBS} newest jobs",
            "status is the queue's own word; outcome says what the job really did (docs/QA_REPORTS.md)",
            "processed_count is null for kinds that report no count",
        ],
    )


def parse_facts(lines: Iterable[str]) -> tuple[dict[str, str], dict[str, list[list[str]]]]:
    """`key=value` lines, and the repeated `container=` and `backup=` lines split on `|`."""
    single: dict[str, str] = {}
    repeated: dict[str, list[list[str]]] = {"container": [], "backup": []}
    for line in lines:
        key, found, value = line.strip().partition("=")
        if not found:
            continue
        if key in repeated:
            repeated[key].append(value.split("|"))
        else:
            single[key] = value
    return single, repeated


def _int(value: str | None) -> int | None:
    return int(value) if value is not None and re.fullmatch(r"\d+", value) else None


def _sha(value: str | None) -> str | None:
    return value if value and re.fullmatch(r"[0-9a-f]{7,40}", value) else None


def _time(value: str | None) -> str | None:
    """Docker's own ISO time, or null (Docker writes year 1 for "never")."""
    ok = value and re.match(r"\d{4}-\d\d-\d\dT\d\d:\d\d", value) and not value.startswith("0001")
    return value if ok else None


def _containers(rows: list[list[str]]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for row in rows:
        if len(row) != 8:
            continue
        name, state, restarts, oom, created, started, image, revision = row
        if re.fullmatch(r"[a-z-]{1,20}", name):
            out[name] = {
                "state": state if re.fullmatch(r"[a-z]{1,12}", state) else None,
                "restarts": _int(restarts),
                "oom_killed": oom == "true",
                "created_at": _time(created),
                "started_at": _time(started),
                "image_id": image.removeprefix("sha256:")[:12] or None,
                "image_commit": _sha(revision),
            }
    return out


def head_migration() -> str | None:
    """The newest migration in this image."""
    folder = Path(__file__).resolve().parents[3] / "api" / "alembic" / "versions"
    names = sorted(p.name[:4] for p in folder.glob("[0-9][0-9][0-9][0-9]_*.py"))
    return names[-1] if names else None


def version_report(lines: Iterable[str]) -> dict[str, Any]:
    now = datetime.now(UTC)
    facts, repeated = parse_facts(lines)
    containers = _containers(repeated["container"])
    with qa_session(timeout_s=QUERY_S) as session:
        migration = session.scalar(text("SELECT version_num FROM alembic_version"))
    expected = {s: _sha(facts.get("expected_web" if s == "web" else "expected_python")) for s in APP_SERVICES}
    services: dict[str, dict[str, Any]] = {}
    mismatches: list[str] = []
    for name in APP_SERVICES:
        c = containers.get(name)
        got, want = (c or {}).get("image_commit"), expected[name]
        services[name] = {
            "image_commit": got,
            "expected_commit": want,
            "image_id": (c or {}).get("image_id"),
            "deployed_at": (c or {}).get("created_at"),
            "matches_checkout": None if got is None or want is None else got == want,
        }
        if c is None:
            mismatches.append(f"{name}: no container")
        elif got is not None and want is not None and got != want:
            mismatches.append(f"{name}: runs {got[:8]}, the checkout expects {want[:8]}")
    head = head_migration()
    if head is not None and migration != head:
        mismatches.append(f"database migration {migration}, the image expects {head}")
    return envelope(
        "version",
        {
            "checkout_commit": _sha(facts.get("checkout_commit")),
            "services": services,
            "database_migration": migration,
            "image_migration": head,
            "scoring_config_version": config_version(),
            "api_commit_from_inside": application_commit(),
            "mismatches": mismatches,
        },
        generated_at=now,
        data_as_of=now,
        snapshot_id=None,
        population=len(APP_SERVICES),
        missing=sum(1 for s in services.values() if s["image_commit"] is None),
        limitations=[
            "image_commit is the commit that last changed the image's own files, so it can be older than "
            "checkout_commit after a change to docs or to the other image",
            "image_commit is null for an image built before the commit label existed (29.12.2026)",
        ],
    )


def last_night(now: datetime) -> tuple[datetime, datetime]:
    """The newest search window that has started: 21:00 to 07:00 Warsaw time."""
    local = now.astimezone(WARSAW)
    start = datetime.combine(local.date(), time(WINDOW_START_HOUR), WARSAW)
    if start > local:
        start = datetime.combine(local.date() - timedelta(days=1), time(WINDOW_START_HOUR), WARSAW)
    end = datetime.combine(start.date() + timedelta(days=1), time(WINDOW_END_HOUR), WARSAW)
    return start, end


def night_samples(path: Path, now: datetime) -> dict[str, Any]:
    start, end = last_night(now)
    rows: list[dict[str, int]] = []
    if path.is_file():
        with path.open(encoding="utf-8") as fh:
            for row in csv.reader(fh):
                if len(row) == 4 and all(re.fullmatch(r"\d+", v) for v in row):
                    at, mem, swap, disk = map(int, row)
                    if start.timestamp() <= at <= end.timestamp():
                        rows.append({"mem": mem, "swap": swap, "disk": disk})

    def lowest(key: str) -> int | None:
        return min((r[key] for r in rows), default=None)

    return {
        "from": start.isoformat(),
        "to": end.isoformat(),
        "samples": len(rows),
        "min_available_memory_mb": None if (v := lowest("mem")) is None else v // 1024,
        "min_free_swap_mb": None if (v := lowest("swap")) is None else v // 1024,
        "min_free_disk_mb": None if (v := lowest("disk")) is None else v // 1024,
    }


def _mb(facts: dict[str, str], key: str) -> int | None:
    value = _int(facts.get(key))
    return None if value is None else value // 1024


def resources_report(lines: Iterable[str]) -> dict[str, Any]:
    now = datetime.now(UTC)
    facts, repeated = parse_facts(lines)
    backups = sorted(
        (
            {"made_at": datetime.fromtimestamp(int(row[0]), UTC).isoformat(), "size_mb": int(row[1]) // 2**20}
            for row in repeated["backup"]
            if len(row) == 2 and _int(row[0]) and _int(row[1])
        ),
        key=lambda b: str(b["made_at"]),
    )
    with qa_session(timeout_s=QUERY_S) as session:
        rows = session.execute(
            text(
                f"{_JOBS} WHERE finished_at IS NOT NULL "
                "AND started_at > now() - make_interval(days => :days) "
                "ORDER BY finished_at - started_at DESC LIMIT :n"
            ),
            {"days": LONGEST_DAYS, "n": LONGEST_JOBS},
        ).mappings()
        longest = [_job(dict(r)) for r in rows]
    night = night_samples(qa_dir() / SAMPLES_FILE, now)
    warnings = []
    if not backups:
        warnings.append("no nightly dump was found")
    if facts.get("backup_upload") not in UPLOADS:
        warnings.append("nothing confirms that the last dump was uploaded")
    if night["samples"] == 0:
        warnings.append("no host samples for the last night: its minimums are unknown")
    journal_from = _int(facts.get("journal_from"))
    week_ago = now - timedelta(days=7)
    journal_covers = journal_from is not None and journal_from <= week_ago.timestamp()
    if not journal_covers:
        warnings.append("the system journal does not reach back 7 days: kernel_oom_kills_7d can be too low")
    load = facts.get("load1", "")
    upload = facts.get("backup_upload")
    return envelope(
        "resources",
        {
            "cpu": {
                "cores": _int(facts.get("cores")),
                "load_1min": float(load) if re.fullmatch(r"\d+(\.\d+)?", load) else None,
            },
            "memory_mb": {"total": _mb(facts, "mem_total_kb"), "available": _mb(facts, "mem_available_kb")},
            "swap_mb": {"total": _mb(facts, "swap_total_kb"), "free": _mb(facts, "swap_free_kb")},
            "disk_mb": {"total": _mb(facts, "disk_total_kb"), "free": _mb(facts, "disk_free_kb")},
            "last_night": night,
            "containers": {
                name: {k: c[k] for k in ("state", "restarts", "oom_killed", "created_at", "started_at")}
                for name, c in sorted(_containers(repeated["container"]).items())
            },
            "kernel_oom_kills_7d": _int(facts.get("oom_kills_7d")),
            "kernel_oom_kills_complete": journal_covers,
            "backup": {
                "last_good": backups[-1] if backups else None,
                "kept_on_disk": len(backups),
                "validation": "listed" if backups else None,
                "upload": upload if upload in UPLOADS else None,
            },
            "longest_jobs": longest,
        },
        generated_at=now,
        data_as_of=now,
        snapshot_id=None,
        population=None,
        missing=None,
        warnings=warnings,
        limitations=[
            "restarts and oom_killed count from the container's creation, so a deploy resets them; "
            "the workers restart on purpose after a quiet spell",
            "a dump gets its final name only after pg_restore could list it (validation: listed); "
            "that is not a restore test",
            f"longest_jobs covers {LONGEST_DAYS} days; last_night uses one sample every 10 minutes",
        ],
    )
