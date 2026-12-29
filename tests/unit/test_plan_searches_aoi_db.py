"""The nightly plan only queues powiats that reach the stored AOI (brief 2.1), read from the `aoi` table."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import select, text

from dclh_pipeline import jobs
from dclh_pipeline.db import session_scope
from dclh_pipeline.db.models import JobRow
from dclh_pipeline.powiat_search import powiats_outside_aoi

pytestmark = [pytest.mark.db, pytest.mark.usefixtures("migrated_db")]


def box(x0: float, x1: float) -> str:
    return f"ST_Multi(ST_GeomFromText('POLYGON(({x0} 0, {x1} 0, {x1} 10, {x0} 10, {x0} 0))', 2180))"


# AOI = x 0..100. West sits inside, "river" straddles the edge, east is outside, edge only touches it, and
# "sliver" reaches 0.1 of its 50.1 width into the AOI (0.2%, like mielecki east of the Vistula).
POWIATS = {
    "0001": box(10, 20),
    "0002": box(90, 110),
    "0003": box(200, 210),
    "0004": box(100, 150),
    "0005": box(99.9, 150),
}


@pytest.fixture(autouse=True)
def tables() -> Iterator[None]:
    def wipe() -> None:
        with session_scope() as session:
            for table in ("jobs", "powiat_priority", "search_runs", "admin_units", "aoi", "sites"):
                session.execute(text(f"DELETE FROM {table}"))

    wipe()
    with session_scope() as session:
        for teryt, geom in POWIATS.items():
            session.execute(
                text(f"INSERT INTO admin_units (teryt, level, name, geom) VALUES (:t, 'powiat', :t, {geom})"),
                {"t": teryt},
            )
    yield
    wipe()


def load_aoi() -> None:
    with session_scope() as session:
        session.execute(text(f"INSERT INTO aoi (geom) VALUES ({box(0, 100)})"))


def test_outside_means_under_one_percent_in_the_aoi_and_a_straddling_powiat_is_inside() -> None:
    load_aoi()
    with session_scope() as session:
        assert powiats_outside_aoi(session) == {"0003", "0004", "0005"}


def test_with_no_aoi_loaded_nothing_is_outside() -> None:
    with session_scope() as session:
        assert powiats_outside_aoi(session) == set()


def plan(monkeypatch: pytest.MonkeyPatch, **payload: object) -> list[str]:
    monkeypatch.setattr(jobs, "SnapshotStore", lambda _raw: SimpleNamespace(current=lambda _id: object()))
    monkeypatch.setattr(jobs, "powiats_from_prg", lambda _snapshot: sorted(POWIATS))
    with session_scope() as session:
        result = jobs._job_plan_searches(session, {"limit": 10, **payload})
        queued = [
            str(p["powiat"]) for p in session.scalars(select(JobRow.payload).where(JobRow.kind == "search"))
        ]
    assert sorted(result["queued"]) == sorted(queued)
    return sorted(queued)


def test_the_plan_skips_powiats_outside_the_aoi(monkeypatch: pytest.MonkeyPatch) -> None:
    load_aoi()
    assert plan(monkeypatch) == ["0001", "0002"]


def add_site(site_id: str, powiat: str, *, excluded: bool = False) -> None:
    with session_scope() as session:
        session.execute(
            text(
                "INSERT INTO sites (site_id, parcel_ids, area_ha, compactness, estimated_mw, score, upside_score, "
                "completeness, excluded, grid_badge, large_campus, split_suggested, detail, scored_at, geom, powiat) "
                "VALUES (:id, ARRAY['p'], 12, 0.5, 72, 50, 0, 0.5, :excluded, 'proxy', false, false, "
                "CAST(:detail AS jsonb), now(), ST_GeomFromText('POINT(1 1)', 2180), :powiat)"
            ),
            {
                "id": site_id,
                "powiat": powiat,
                "excluded": excluded,
                "detail": '{"score": {"exclusions": []}}',
            },
        )


def site(site_id: str) -> tuple[bool, list[str]]:
    with session_scope() as session:
        excluded, detail = session.execute(
            text("SELECT excluded, detail FROM sites WHERE site_id = :id"), {"id": site_id}
        ).one()
    return excluded, [e["key"] for e in detail["score"]["exclusions"]]


def test_the_plan_hides_sites_found_earlier_outside_the_aoi_once(monkeypatch: pytest.MonkeyPatch) -> None:
    load_aoi()
    add_site("in", "0002")
    add_site("sliver", "0005")
    add_site("east", "0003", excluded=True)  # already excluded for another reason: left alone
    plan(monkeypatch)
    assert site("in") == (False, [])
    assert site("sliver") == (True, ["outside_aoi"])
    assert site("east") == (True, [])
    with session_scope() as session:
        assert (
            jobs.hide_sites_outside_aoi(session, powiats_outside_aoi(session)) == 0
        )  # second run: no change
    assert site("sliver") == (True, ["outside_aoi"])


def test_a_failed_hide_does_not_stop_the_plan(monkeypatch: pytest.MonkeyPatch) -> None:
    from sqlalchemy.exc import OperationalError

    def deadlock(_session: object, _outside: object) -> int:
        raise OperationalError("UPDATE sites", {}, Exception("deadlock detected"))

    load_aoi()
    add_site("sliver", "0005")
    monkeypatch.setattr(jobs, "hide_sites_outside_aoi", deadlock)
    assert plan(monkeypatch) == ["0001", "0002"]
    assert site("sliver") == (False, [])


def test_a_priority_powiat_outside_the_aoi_is_not_searched(monkeypatch: pytest.MonkeyPatch) -> None:
    load_aoi()
    assert plan(monkeypatch, priority=["0003"]) == ["0001", "0002"]


def test_without_an_aoi_the_plan_searches_everything(monkeypatch: pytest.MonkeyPatch) -> None:
    assert plan(monkeypatch) == ["0001", "0002", "0003", "0004", "0005"]


def plan_result(monkeypatch: pytest.MonkeyPatch, sampling: str) -> dict[str, object]:
    cfg = jobs.load_scoring()
    monkeypatch.setattr(
        jobs,
        "load_scoring",
        lambda: cfg.model_copy(update={"search": cfg.search.model_copy(update={"sampling": sampling})}),
    )
    monkeypatch.setattr(jobs, "SnapshotStore", lambda _raw: SimpleNamespace(current=lambda _id: object()))
    monkeypatch.setattr(jobs, "powiats_from_prg", lambda _snapshot: sorted(POWIATS))
    with session_scope() as session:
        return jobs._job_plan_searches(session, {"limit": 10})


def deepen_payloads() -> list[dict[str, object]]:
    with session_scope() as session:
        return list(
            session.scalars(select(JobRow.payload).where(JobRow.kind == "deepen").order_by(JobRow.id))
        )


def test_deferred_sampling_queues_one_deepen_job_before_the_searches(monkeypatch: pytest.MonkeyPatch) -> None:
    result = plan_result(monkeypatch, "deferred")
    [payload] = deepen_payloads()
    # A slot of its own at the start of the night, so the searches cannot use up its time.
    assert payload["all"] is True
    slot_end = datetime.fromisoformat(str(payload["not_after"]))
    assert slot_end <= datetime.fromisoformat(str(result["not_after"]))
    assert slot_end <= datetime.now(UTC) + timedelta(hours=2)
    assert result["deepen_job"] is not None
    # A second plan while that job waits (or runs, after an overrunning night) does not stack another.
    again = plan_result(monkeypatch, "deferred")
    assert again["deepen_job"] is None and len(deepen_payloads()) == 1
    # The worker takes the oldest job first: deepen is claimed before the searches of the same plan.
    with session_scope() as session:
        first = jobs.claim_next(session)
        assert first is not None and first.kind == "deepen"


def test_inline_sampling_queues_no_deepen_job(monkeypatch: pytest.MonkeyPatch) -> None:
    assert plan_result(monkeypatch, "inline")["deepen_job"] is None
    assert deepen_payloads() == []
