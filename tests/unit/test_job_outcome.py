"""What a job really did: completed, partial, skipped or failed, with a reason code instead of the raw error."""

from __future__ import annotations

from typing import Any

import pytest

from dclh_pipeline.job_outcome import JobOutcome, job_outcome


@pytest.mark.parametrize(
    ("kind", "status", "summary", "expected"),
    [
        ("search", "pending", None, JobOutcome("pending")),
        ("search", "running", {}, JobOutcome("running")),
        ("search", "done", {"sites": 12}, JobOutcome("completed", processed=12)),
        (
            "search",
            "done",
            {"sites": 0},
            JobOutcome("completed", processed=0),
        ),  # nothing found is a full search
        ("search", "done", None, JobOutcome("completed")),
        (
            "search",
            "done",
            {"skipped": "after the night window closed"},
            JobOutcome("skipped", "window_closed", None, 0),
        ),
        (
            "search",
            "done",
            {"skipped": "after the night window closed", "stopped_before": "score"},
            JobOutcome("skipped", "window_closed", "score", 0),
        ),
        (
            "search",
            "done",
            {"skipped": "too little time left in the night window"},
            JobOutcome("skipped", "too_little_time", None, 0),
        ),
        (
            "search",
            "done",
            {"sites": 3, "ru_budget_exhausted": True},
            JobOutcome("partial", "plan_register_incomplete", None, 3),
        ),
        (
            "deepen",
            "done",
            {"deepened": 600, "stopped_before": "the night window closed"},
            JobOutcome("partial", "window_closed", "the night window closed", 600),
        ),
        (
            "deepen",
            "done",
            {"deepened": 0, "stopped_before": "the night window closed"},
            JobOutcome("skipped", "window_closed", "the night window closed", 0),
        ),
        (
            "deepen",
            "done",
            {"deepened": 50, "stopped_before": None, "chunks_failed": 1},
            JobOutcome("partial", "source_failed_for_some", None, 50),
        ),
        (
            "deepen",
            "done",
            {"deepened": 4, "skipped_locked": 1},
            JobOutcome("partial", "sites_locked", None, 4),
        ),
        ("plan_searches", "done", {"queued": ["0201", "0202"]}, JobOutcome("completed", processed=2)),
        ("discover", "done", {"status_counts": {"ok": 1}}, JobOutcome("completed")),
    ],
)
def test_outcome(kind: str, status: str, summary: dict[str, Any] | None, expected: JobOutcome) -> None:
    assert job_outcome(kind, status, summary) == expected


@pytest.mark.parametrize(
    ("error", "code"),
    [
        ("interrupted: worker stopped before the job finished", "worker_restarted"),
        ("OSError: [Errno 28] only 2.9 GB free in /data", "disk_full"),
        ("MemoryError: ", "out_of_memory"),
        ("ReadTimeout: The read operation timed out", "source_timeout"),
        ("ConnectError: [Errno 111] Connection refused", "source_unreachable"),
        (
            "HTTPStatusError: Server error '502' for url 'https://x.example/?id=143402_2.0001.1'",
            "source_http_error",
        ),
        ("IntegrityError: duplicate key", "database_error"),
        ("ValueError: secret 143402_2.0001.1", "other_error"),
        (None, "other_error"),
    ],
)
def test_a_failure_gives_a_code_and_never_its_text(error: str | None, code: str) -> None:
    assert job_outcome("search", "failed", {}, error) == JobOutcome("failed", code)
