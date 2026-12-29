"""The admin job-health endpoint against a real database (the rules live in SQL)."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from dclh_api.main import create_app
from dclh_api.security import current_user
from dclh_pipeline.db import session_scope
from dclh_pipeline.db.models import UserRow

pytestmark = [pytest.mark.db, pytest.mark.usefixtures("migrated_db")]

HOUR = timedelta(hours=1)
SEEN_EMAIL = "seen@example.org"


def as_user(role: str) -> TestClient:
    app = create_app()
    app.dependency_overrides[current_user] = lambda: UserRow(email="t@example.org", role=role)
    return TestClient(app)


@pytest.fixture
def admin() -> Iterator[TestClient]:
    with as_user("admin") as c:
        yield c


@pytest.fixture(autouse=True)
def clean_tables() -> Iterator[None]:
    def wipe() -> None:
        with session_scope() as session:
            session.execute(text("DELETE FROM jobs"))
            session.execute(text("DELETE FROM runs"))
            session.execute(text("DELETE FROM admin_units"))
            session.execute(text("DELETE FROM users WHERE email = :e"), {"e": SEEN_EMAIL})

    wipe()
    yield
    wipe()


def add_job(
    kind: str,
    status: str,
    *,
    powiat: str | None = None,
    age: timedelta = timedelta(0),
    error: str | None = None,
) -> None:
    payload = json.dumps({"powiat": powiat} if powiat else {})
    with session_scope() as session:
        session.execute(
            text(
                "INSERT INTO jobs (kind, status, payload, error, created_at, finished_at) VALUES "
                "(:kind, :status, CAST(:payload AS jsonb), :error, now() - :age, now() - :age)"
            ),
            {"kind": kind, "status": status, "payload": payload, "error": error, "age": age},
        )


def get(client: TestClient) -> dict[str, Any]:
    response = client.get("/api/ops/jobs")
    assert response.status_code == 200
    body: dict[str, Any] = response.json()
    return body


def test_a_member_gets_403_and_no_job_data() -> None:
    with as_user("member") as member:
        assert member.get("/api/ops/jobs").status_code == 403


def test_an_empty_queue_needs_no_attention(admin: TestClient) -> None:
    body = get(admin)
    assert body["counts"] == {"pending": 0, "running": 0, "done": 0, "failed": 0}
    assert body["attention"] == 0 and body["failing_powiats"] == [] and body["recent"] == []


def test_counts_cover_the_last_24_hours_but_every_open_job(admin: TestClient) -> None:
    add_job("search", "done", powiat="0201")
    add_job("search", "failed", powiat="0202", error="boom")
    add_job("search", "done", powiat="0203", age=30 * HOUR)  # too old to count
    add_job("search", "pending", powiat="0204", age=30 * HOUR)  # open jobs always count
    add_job("search", "running", powiat="0205")
    assert get(admin)["counts"] == {"pending": 1, "running": 1, "done": 1, "failed": 1}


def test_a_powiat_fails_only_while_its_latest_search_failed(admin: TestClient) -> None:
    add_job("search", "failed", powiat="0201", age=3 * HOUR, error="old failure")
    add_job("search", "done", powiat="0201", age=2 * HOUR)  # recovered
    add_job("search", "done", powiat="0202", age=3 * HOUR)
    add_job("search", "failed", powiat="0202", age=2 * HOUR, error="IntegrityError: duplicate key")
    add_job("search", "failed", powiat="0203", age=3 * HOUR, error="older failure")
    add_job("search", "running", powiat="0203")  # a retry in flight must not hide the failure
    body = get(admin)
    assert [(p["teryt"], p["error"]) for p in body["failing_powiats"]] == [
        ("0202", "IntegrityError: duplicate key"),
        ("0203", "older failure"),
    ]
    assert body["attention"] == 2


def test_attention_adds_failed_non_search_jobs_of_the_last_day_only(admin: TestClient) -> None:
    add_job("search", "failed", powiat="0201", error="x")
    add_job("discover", "failed", error="y")
    add_job("discover", "failed", age=48 * HOUR, error="stale")
    assert get(admin)["attention"] == 2  # one failing powiat + one recent discover failure


def test_recent_jobs_are_newest_first_with_powiat_name_and_a_cut_error(admin: TestClient) -> None:
    with session_scope() as session:
        session.execute(
            text(
                "INSERT INTO admin_units (teryt, level, name, geom) VALUES ('0201', 'powiat', 'powiat bolesławiecki', "
                "ST_Multi(ST_GeomFromText('POLYGON((0 0, 1 0, 1 1, 0 0))', 2180)))"
            )
        )
    add_job("search", "failed", powiat="0201", age=HOUR, error="e" * 1_000)
    add_job("discover", "done")
    recent = get(admin)["recent"]
    assert [j["kind"] for j in recent] == ["discover", "search"]
    assert recent[1]["powiat"] == "0201" and recent[1]["powiat_name"] == "powiat bolesławiecki"
    assert len(recent[1]["error"]) == 300


def test_a_search_skipped_after_the_night_window_is_marked_skipped_not_just_done(admin: TestClient) -> None:
    with session_scope() as session:
        run_id = session.execute(
            text(
                "INSERT INTO runs (kind, status, summary) "
                "VALUES ('search', 'ok', CAST(:s AS jsonb)) RETURNING id"
            ),
            {"s": json.dumps({"powiat": "0201", "skipped": "after the night window closed"})},
        ).scalar_one()
        session.execute(
            text(
                "INSERT INTO jobs (kind, status, payload, run_id, finished_at) "
                "VALUES ('search', 'done', CAST(:p AS jsonb), :run, now())"
            ),
            {"p": json.dumps({"powiat": "0201"}), "run": run_id},
        )
    add_job("search", "done", powiat="0202")  # a real search: no run summary, so not skipped
    by_powiat = {j["powiat"]: j for j in get(admin)["recent"]}
    assert by_powiat["0201"]["skipped"] is True
    assert by_powiat["0202"]["skipped"] is False
    assert (by_powiat["0201"]["outcome"], by_powiat["0201"]["reason_code"]) == ("skipped", "window_closed")
    assert (by_powiat["0202"]["outcome"], by_powiat["0202"]["reason_code"]) == ("completed", None)


def test_a_skipped_search_does_not_hide_the_failure_before_it(admin: TestClient) -> None:
    add_job("search", "failed", powiat="0201", age=2 * HOUR, error="x")
    with session_scope() as session:
        session.execute(
            text(
                "WITH r AS (INSERT INTO runs (kind, status, summary) VALUES ('search', 'ok', "
                """'{"skipped": "too little time left in the night window"}') RETURNING id) """
                "INSERT INTO jobs (kind, status, payload, run_id, finished_at) "
                """SELECT 'search', 'done', '{"powiat": "0201"}', id, now() FROM r"""
            )
        )
    assert [p["teryt"] for p in get(admin)["failing_powiats"]] == ["0201"]


def seen_client(role: str = "admin") -> TestClient:
    """A client for a stored user, so `jobs_seen_at` has a row to live on. Each call is another "device"."""
    with session_scope() as session:
        session.execute(
            text(
                "INSERT INTO users (email, password_hash, role) VALUES (:e, 'x', :r) "
                "ON CONFLICT (email) DO NOTHING"
            ),
            {"e": SEEN_EMAIL, "r": role},
        )
    app = create_app()
    app.dependency_overrides[current_user] = lambda: UserRow(email=SEEN_EMAIL, role=role)
    return TestClient(app)


def test_seen_at_is_empty_until_the_account_marks_failures_seen() -> None:
    with seen_client() as c:
        assert get(c)["seen_at"] is None


def test_seen_is_per_account_so_another_device_sees_it(admin: TestClient) -> None:
    failure = datetime.now(UTC) - HOUR
    with seen_client() as phone:
        response = phone.post("/api/ops/jobs/seen", json={"up_to": failure.isoformat()})
        assert response.status_code == 200
    with seen_client() as laptop:  # same account, new client
        assert datetime.fromisoformat(get(laptop)["seen_at"]) == failure
    assert get(admin)["seen_at"] is None  # another account is untouched


def test_seen_never_moves_backwards_or_into_the_future() -> None:
    now = datetime.now(UTC)
    with seen_client() as c:
        c.post("/api/ops/jobs/seen", json={"up_to": (now - HOUR).isoformat()})
        c.post("/api/ops/jobs/seen", json={"up_to": (now - 3 * HOUR).isoformat()})
        assert datetime.fromisoformat(get(c)["seen_at"]) == now - HOUR
        c.post("/api/ops/jobs/seen", json={"up_to": (now + 5 * HOUR).isoformat()})
        assert datetime.fromisoformat(get(c)["seen_at"]) <= datetime.now(UTC)


def test_seen_without_a_time_uses_the_server_clock() -> None:
    before = datetime.now(UTC)
    with seen_client() as c:
        assert c.post("/api/ops/jobs/seen", json={}).status_code == 200
        assert datetime.fromisoformat(get(c)["seen_at"]) >= before


def test_a_member_cannot_mark_seen() -> None:
    with as_user("member") as member:
        assert member.post("/api/ops/jobs/seen", json={}).status_code == 403
