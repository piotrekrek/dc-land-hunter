"""The QA role and the reports made on request, on a real database: they read little and write nothing."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from dclh_pipeline.db import session_scope
from dclh_pipeline.qa import live
from dclh_pipeline.qa.common import pseudonym, pseudonym_key, qa_session, share

pytestmark = [pytest.mark.db, pytest.mark.usefixtures("migrated_db")]
SECRET = "143402_2.0001.77/3"
FACTS = [
    f"checkout_commit={'c' * 40}",
    f"expected_python={'a' * 40}",
    f"expected_web={'b' * 40}",
    f"container=api|running|0|false|2026-12-29T10:04:45.9Z|2026-12-29T10:05:00Z|sha256:{'1' * 64}|{'a' * 40}",
    f"container=worker|running|3|true|2026-12-29T10:04:45.9Z|2026-12-29T10:05:00Z|sha256:{'1' * 64}|{'d' * 40}",
    f"container=web|running|0|false|2026-12-29T10:04:45.9Z|0001-01-01T00:00:00Z|sha256:{'2' * 64}|",
    "container=evil name|x",
    "rm -rf /",
]


@pytest.fixture(autouse=True)
def jobs() -> Iterator[None]:
    def wipe() -> None:
        with session_scope() as session:
            session.execute(text("DELETE FROM jobs"))
            session.execute(text("DELETE FROM runs"))

    wipe()
    with session_scope() as session:
        run = session.execute(
            text(
                "INSERT INTO runs (kind, status, summary) VALUES ('search', 'ok', CAST(:s AS jsonb)) RETURNING id"
            ),
            {"s": json.dumps({"skipped": "after the night window closed", "stopped_before": "score"})},
        ).scalar_one()
        session.execute(
            text(
                "INSERT INTO jobs (kind, status, payload, requested_by, run_id, error, started_at, finished_at) VALUES "
                "('search', 'done', '{\"powiat\": \"0201\"}', 'planner', :run, NULL, now() - interval '9 s', now()), "
                "('check_parcel', 'failed', CAST(:p AS jsonb), 'ala@example.org', NULL, :e, now(), now())"
            ),
            {
                "run": run,
                "p": json.dumps({"parcel_id": SECRET}),
                "e": f"ValueError: parcel {SECRET} not found",
            },
        )
    yield
    wipe()


def test_jobs_say_what_happened_without_payload_person_or_raw_error() -> None:
    report = live.jobs_report()
    failed, search = report["data"]["jobs"]
    assert (search["status"], search["outcome"], search["skipped"]) == ("done", "skipped", True)
    assert (search["stopped_before"], search["reason_code"], search["powiat"]) == (
        "score",
        "window_closed",
        "0201",
    )
    assert search["duration_s"] == 9.0
    assert (failed["outcome"], failed["reason_code"], failed["powiat"]) == ("failed", "other_error", None)
    raw = json.dumps(report)
    assert SECRET not in raw and "example.org" not in raw


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT email FROM users",
        "SELECT payload FROM jobs",
        "SELECT parcel_ids FROM sites",
        "SELECT * FROM project_cards",
        "SELECT * FROM site_feedback",
        "SELECT * FROM sessions",
        "SELECT * FROM parcel_checks",
    ],
)
def test_the_role_cannot_read_people_notes_or_parcels(sql: str) -> None:
    with pytest.raises(DBAPIError, match="permission denied"), qa_session(timeout_s=5) as session:
        session.execute(text(sql))


def test_the_session_cannot_write_and_long_queries_stop() -> None:
    with pytest.raises(DBAPIError, match=r"read-only|permission denied"), qa_session(timeout_s=5) as session:
        session.execute(text("DELETE FROM search_runs"))
    with pytest.raises(DBAPIError, match="statement timeout"), qa_session(timeout_s=1) as session:
        session.execute(text("SELECT pg_sleep(3)"))
    with qa_session(timeout_s=5) as session:  # and the pooled connection is itself again
        assert session.scalar(text("SELECT count(*) FROM search_runs")) == 0
    with session_scope() as session:
        assert session.scalar(text("SELECT current_user")) != "dclh_qa"


def test_version_names_the_services_that_do_not_run_the_checkout() -> None:
    data = live.version_report(FACTS)["data"]
    assert data["services"]["api"]["matches_checkout"] is True
    assert data["services"]["worker"]["matches_checkout"] is False
    assert (
        data["services"]["web"]["matches_checkout"] is None
    )  # an image from before the label: unknown, not wrong
    assert data["services"]["web"]["image_commit"] is None
    assert data["database_migration"] == data["image_migration"]
    assert sorted(m.split(":")[0] for m in data["mismatches"]) == ["check-worker", "scheduler", "worker"]


def test_resources_report_last_night_and_the_newest_dump(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(live, "qa_dir", lambda: tmp_path)
    start, _ = live.last_night(datetime.now(UTC))
    at = int(start.timestamp())
    (tmp_path / live.SAMPLES_FILE).write_text(
        f"{at - 60},1,1,1\n{at + 60},2048000,1024000,9000000\n{at + 660},1024000,2048000,8000000\nbroken\n"
    )
    facts = [
        "cores=2", "load1=0.42", "mem_total_kb=4096000", "disk_free_kb=1024", "oom_kills_7d=0",
        "backup=1798500000|1855251129", "backup=1798400000|1791494788", "backup_upload=ok", *FACTS,
    ]  # fmt: skip
    report = live.resources_report(facts)
    data = report["data"]
    night = data["last_night"]
    assert (night["samples"], night["min_available_memory_mb"], night["min_free_disk_mb"]) == (2, 1000, 7812)
    assert data["backup"]["last_good"]["made_at"] == datetime.fromtimestamp(1798500000, UTC).isoformat()
    assert (data["cpu"]["load_1min"], data["disk_mb"]["free"], data["memory_mb"]["available"]) == (
        0.42,
        1,
        None,
    )
    assert data["containers"]["worker"]["oom_killed"] is True
    assert data["containers"]["web"]["started_at"] is None
    assert data["longest_jobs"][0]["kind"] == "search"
    assert data["kernel_oom_kills_complete"] is False  # nothing says how far back the journal goes
    old = int(datetime.now(UTC).timestamp()) - 8 * 86_400
    assert live.resources_report([*facts, f"journal_from={old}"])["data"]["kernel_oom_kills_complete"] is True
    empty = live.resources_report([])
    assert empty["data"]["backup"]["upload"] is None
    assert any("uploaded" in w for w in empty["warnings"])


@pytest.mark.parametrize(
    ("now", "start", "end"),
    [
        ("2026-12-29T12:00+01:00", "2026-12-28T21:00+01:00", "2026-12-29T07:00+01:00"),
        ("2026-12-29T23:00+01:00", "2026-12-29T21:00+01:00", "2026-12-30T07:00+01:00"),
        ("2027-03-28T12:00+02:00", "2027-03-27T21:00+01:00", "2027-03-28T07:00+02:00"),  # clocks changed
    ],
)
def test_last_night_is_the_newest_window_that_has_started(now: str, start: str, end: str) -> None:
    got = live.last_night(datetime.fromisoformat(now))
    assert got == (datetime.fromisoformat(start), datetime.fromisoformat(end))


def test_shares_name_their_denominator_and_pseudonyms_are_stable(tmp_path: Path) -> None:
    assert share(1, 3, "sites") == {"n": 1, "of": 3, "of_what": "sites", "pct": 33.33}
    assert share(0, 0, "sites")["pct"] is None
    key = pseudonym_key(tmp_path)
    assert pseudonym_key(tmp_path) == key and (tmp_path / "pseudonym.key").stat().st_mode & 0o077 == 0
    assert pseudonym(key, "site-1") == pseudonym(key, "site-1") != pseudonym(b"other", "site-1")
    assert "site-1" not in pseudonym(key, "site-1")
