"""What a job really did. `jobs.status` only says that the worker finished it: a search that the night window
stopped is "done" there too, although it saved nothing.

Used by Zadania (`/api/ops/jobs`) and by `dclh qa jobs`. The reason is a short code, never the raw error: an
error text can hold URLs and parcel ids.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

Outcome = Literal["pending", "running", "completed", "partial", "skipped", "failed"]

# First match wins. The text is `<exception class>: <message>` (`jobs.execute`).
_ERROR_CODES: tuple[tuple[str, str], ...] = (
    (r"^interrupted: worker stopped", "worker_restarted"),
    (r"Errno 28|No space left|free in /data", "disk_full"),
    (r"^MemoryError|Cannot allocate memory", "out_of_memory"),
    (r"Timeout|timed out", "source_timeout"),
    (r"ConnectError|ReadError|RemoteProtocolError|ConnectionError", "source_unreachable"),
    (r"^HTTPStatusError", "source_http_error"),
    (r"^DocumentNotFoundError", "source_document_moved"),
    (r"^ParseError|not well-formed", "source_bad_data"),
    (r"^RuntimeError: not refreshed", "source_not_refreshed"),
    (r"^(IntegrityError|OperationalError|ProgrammingError|DataError)", "database_error"),
)
# What each kind of job counts as its work, in `runs.summary`.
_PROCESSED = {"search": "sites", "deepen": "deepened", "deepen_site": "deepened", "plan_searches": "queued"}


@dataclass(frozen=True)
class JobOutcome:
    outcome: Outcome
    reason_code: str | None = None
    stopped_before: str | None = None  # the step the night window cut off
    processed: int | None = None  # None when the kind reports no count


def error_code(error: str) -> str:
    return next((code for pattern, code in _ERROR_CODES if re.search(pattern, error)), "other_error")


def job_outcome(
    kind: str, status: str, summary: Mapping[str, Any] | None, error: str | None = None
) -> JobOutcome:
    """`partial` saved some of its work, `skipped` saved nothing and is tried again. A job without a run
    summary (older than the summaries) counts as completed when the worker finished it."""
    if status in ("pending", "running"):
        return JobOutcome("pending" if status == "pending" else "running")
    if status == "failed":
        return JobOutcome("failed", error_code(error or ""))
    data = summary or {}
    counted = data.get(_PROCESSED.get(kind, ""))
    processed = len(counted) if isinstance(counted, list) else counted if isinstance(counted, int) else None
    stopped = data.get("stopped_before")
    stopped = str(stopped) if stopped else None
    if skipped := data.get("skipped"):
        code = "too_little_time" if "too little time" in str(skipped) else "window_closed"
        return JobOutcome("skipped", code, stopped, 0)
    if stopped:
        return JobOutcome("partial" if processed else "skipped", "window_closed", stopped, processed)
    if data.get("ru_budget_exhausted"):
        return JobOutcome("partial", "plan_register_incomplete", None, processed)
    if data.get("chunks_failed"):
        return JobOutcome("partial", "source_failed_for_some", None, processed)
    if data.get("skipped_locked"):
        return JobOutcome("partial", "sites_locked", None, processed)
    return JobOutcome("completed", None, None, processed)
