"""Site feedback ("Zgłoś błąd") against a real PostGIS database."""

# ruff: noqa: F811  (pytest fixtures imported from test_sites_db are used as arguments)

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from dclh_api.main import create_app
from dclh_pipeline.db import session_scope
from dclh_pipeline.db.models import UserRow
from tests.unit.test_sites_db import _as, _site_id, _user, ann, bob, seeded  # noqa: F401  (fixtures)

pytestmark = [pytest.mark.db, pytest.mark.usefixtures("migrated_db")]


@pytest.fixture(autouse=True)
def _no_feedback() -> Iterator[None]:
    with session_scope() as session:
        session.execute(text("DELETE FROM site_feedback"))
    yield
    with session_scope() as session:
        session.execute(text("DELETE FROM site_feedback"))
        session.execute(text("DELETE FROM sites"))


@pytest.fixture
def admin() -> Iterator[TestClient]:
    user = _user("root@example.org")
    with session_scope() as session:
        session.execute(text("UPDATE users SET role = 'admin' WHERE id = :i"), {"i": user.id})
    yield from _as(UserRow(id=user.id, email=user.email, role="admin"))


def _count() -> int:
    with session_scope() as session:
        return int(session.execute(text("SELECT count(*) FROM site_feedback")).scalar_one())


def _post(client: TestClient, sid: str, **body: object):
    return client.post(f"/api/sites/{sid}/feedback", json=body)


def test_report_is_created_with_a_snapshot(seeded: None, ann: TestClient) -> None:
    sid = _site_id(ann)
    out = _post(ann, sid, reason="built_up", comment="  trzy hale na północy  ")
    assert out.status_code == 201
    body = out.json()
    assert body["reason"] == "built_up" and body["comment"] == "trzy hale na północy"
    assert (
        body["status"] == "new" and body["author_email"] == "ann@example.org" and body["can_delete"] is True
    )
    snap = body["snapshot"]
    assert snap["parcel_ids"] and snap["area_ha"] > 0 and snap["score"] is not None
    assert -180 < snap["lon"] < 180 and -90 < snap["lat"] < 90
    assert {
        "teryt",
        "powiat",
        "gmina",
        "verdict_built",
        "verdict_container",
        "scored_at",
        "built_up_pct",
    } <= set(snap)


def test_empty_comment_is_stored_as_null(seeded: None, ann: TestClient) -> None:
    assert _post(ann, _site_id(ann), reason="zoning", comment="   ").json()["comment"] is None


@pytest.mark.parametrize(
    "body",
    [
        {"reason": "nonsense"},
        {"reason": "other"},
        {"reason": "other", "comment": "   "},
        {"reason": "built_up", "comment": "x" * 1001},
        {},
    ],
)
def test_bad_reports_are_422(seeded: None, ann: TestClient, body: dict[str, str]) -> None:
    assert _post(ann, _site_id(ann), **body).status_code == 422
    assert _count() == 0


def test_limit_is_exactly_1000(seeded: None, ann: TestClient) -> None:
    assert _post(ann, _site_id(ann), reason="other", comment="x" * 1000).status_code == 201


def test_unknown_site_is_404(seeded: None, ann: TestClient) -> None:
    assert _post(ann, "nope", reason="built_up").status_code == 404
    assert _count() == 0


def test_anonymous_gets_401(seeded: None) -> None:
    with TestClient(create_app()) as anon:
        assert anon.post("/api/sites/x/feedback", json={"reason": "built_up"}).status_code == 401
        assert anon.get("/api/sites/x/feedback").status_code == 401
        assert anon.get("/api/feedback").status_code == 401
        assert anon.get("/api/feedback.csv").status_code == 401
        assert anon.patch("/api/feedback/1", json={"status": "fixed"}).status_code == 401
        assert anon.delete("/api/feedback/1").status_code == 401


def test_site_card_counts_open_reports_and_names_the_top_reason(
    seeded: None,
    ann: TestClient,
    bob: TestClient,
) -> None:
    sid = _site_id(ann)
    card = ann.get(f"/api/sites/{sid}").json()
    assert card["feedback_open"] == 0 and card["feedback_top_reason"] is None
    _post(ann, sid, reason="grid", comment="brak GPZ")
    _post(ann, sid, reason="built_up")
    _post(bob, sid, reason="built_up")
    card = bob.get(f"/api/sites/{sid}").json()
    assert card["feedback_open"] == 3 and card["feedback_top_reason"] == "built_up"
    reports = bob.get(f"/api/sites/{sid}/feedback").json()
    assert len(reports) == 3
    assert [r["can_delete"] for r in reports] == [True, False, False]  # newest first: bob's own one


def test_reports_survive_a_site_that_left_the_list(seeded: None, ann: TestClient) -> None:
    sid = _site_id(ann)
    _post(ann, sid, reason="unavailable")
    with session_scope() as session:
        session.execute(text("DELETE FROM sites"))
    assert len(ann.get(f"/api/sites/{sid}/feedback").json()) == 1
    assert ann.get("/api/feedback").json()["total"] == 1


def test_list_filters_and_pages(seeded: None, ann: TestClient, admin: TestClient) -> None:
    sid = _site_id(ann)
    first = _post(ann, sid, reason="built_up").json()["id"]
    _post(ann, sid, reason="grid", comment="x")
    assert admin.patch(f"/api/feedback/{first}", json={"status": "confirmed"}).status_code == 200
    assert ann.get("/api/feedback").json()["total"] == 2
    assert ann.get("/api/feedback", params={"status": "confirmed"}).json()["total"] == 1
    assert ann.get("/api/feedback", params={"reason": "grid"}).json()["items"][0]["reason"] == "grid"
    assert ann.get("/api/feedback", params={"status": "new", "reason": "built_up"}).json()["total"] == 0
    page = ann.get("/api/feedback", params={"limit": 1, "offset": 1}).json()
    assert page["total"] == 2 and len(page["items"]) == 1
    assert ann.get("/api/feedback", params={"status": "bogus"}).status_code == 422


def test_only_an_admin_changes_the_status(seeded: None, ann: TestClient, admin: TestClient) -> None:
    fid = _post(ann, _site_id(ann), reason="built_up").json()["id"]
    assert ann.patch(f"/api/feedback/{fid}", json={"status": "confirmed"}).status_code == 403
    done = admin.patch(f"/api/feedback/{fid}", json={"status": "confirmed"}).json()
    assert done["status"] == "confirmed" and done["resolved_at"] is not None
    reopened = admin.patch(f"/api/feedback/{fid}", json={"status": "new"}).json()
    assert reopened["status"] == "new" and reopened["resolved_at"] is None
    assert admin.patch(f"/api/feedback/{fid}", json={"status": "bogus"}).status_code == 422
    assert admin.patch("/api/feedback/999999", json={"status": "fixed"}).status_code == 404
    with session_scope() as session:
        assert session.execute(text("SELECT resolved_by FROM site_feedback")).scalar_one() is None


def test_resolved_reports_leave_the_open_count(seeded: None, ann: TestClient, admin: TestClient) -> None:
    sid = _site_id(ann)
    fid = _post(ann, sid, reason="built_up").json()["id"]
    admin.patch(f"/api/feedback/{fid}", json={"status": "rejected"})
    assert ann.get(f"/api/sites/{sid}").json()["feedback_open"] == 0


def test_delete_by_author_admin_and_not_by_others(
    seeded: None,
    ann: TestClient,
    bob: TestClient,
    admin: TestClient,
) -> None:
    sid = _site_id(ann)
    mine = _post(ann, sid, reason="built_up").json()["id"]
    assert bob.delete(f"/api/feedback/{mine}").status_code == 403
    assert _count() == 1
    assert ann.delete(f"/api/feedback/{mine}").status_code == 204
    assert _count() == 0
    assert ann.delete(f"/api/feedback/{mine}").status_code == 204  # idempotent
    theirs = _post(bob, sid, reason="zoning").json()["id"]
    assert admin.delete(f"/api/feedback/{theirs}").status_code == 204
    assert _count() == 0


def test_csv_has_bom_header_and_polish_text(seeded: None, ann: TestClient) -> None:
    _post(ann, _site_id(ann), reason="other", comment="=1+1; zażółć gęślą jaźń")
    out = ann.get("/api/feedback.csv")
    assert out.status_code == 200 and out.headers["content-type"].startswith("text/csv")
    assert "attachment" in out.headers["content-disposition"]
    raw = out.content
    assert raw.startswith(b"\xef\xbb\xbf")
    lines = raw.decode("utf-8-sig").splitlines()
    assert lines[0].startswith("id;data;site_id;") and "powód;opis;status" in lines[0]
    assert "'=1+1; zażółć gęślą jaźń" in lines[1] or '"\'=1+1; zażółć gęślą jaźń"' in lines[1]
    assert (
        ann.get("/api/feedback.csv", params={"status": "fixed"}).content.decode("utf-8-sig").count("\n") == 1
    )


def test_author_deleted_keeps_the_report(seeded: None, ann: TestClient) -> None:
    fid = _post(ann, _site_id(ann), reason="built_up").json()["id"]
    with session_scope() as session:
        session.execute(text("UPDATE site_feedback SET created_by = NULL WHERE id = :i"), {"i": fid})
    row = ann.get("/api/feedback").json()["items"][0]
    assert row["author_email"] is None and row["can_delete"] is False
