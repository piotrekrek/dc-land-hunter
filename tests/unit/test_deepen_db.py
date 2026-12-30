"""F2: the `deepen` job fills level 2 (soil, KIMPZP zoning) of stored sites, and a re-search keeps it."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from shapely.geometry.base import BaseGeometry
from sqlalchemy import text

from dclh_pipeline import built_up
from dclh_pipeline.db import session_scope
from dclh_pipeline.deepen import Level2Sample, apply_sample, qualifying_site_ids, run_deepen
from dclh_pipeline.model.features import ZoningLayer
from dclh_pipeline.model.provenance import Confidence
from dclh_pipeline.model.sites import Site
from dclh_pipeline.powiat_search import hide_sites_outside_aoi
from dclh_pipeline.rescore import rescore_all
from dclh_pipeline.scoring.level2 import Outcome, due_layers
from dclh_pipeline.scoring.run import score_candidates, write_sites
from dclh_pipeline.scoring.types import Fact, ZoningKind
from tests.unit.test_scoring_run import CFG as RUN_CFG
from tests.unit.test_scoring_run import layers, parcel_sites

pytestmark = [pytest.mark.db, pytest.mark.usefixtures("migrated_db")]

CFG = RUN_CFG.model_copy(update={"area_zones": ()})
SCORED_AT = datetime(2026, 10, 10, 6, 0, tzinfo=UTC)
POWIAT = "1421"
AS_OF = datetime(2026, 12, 21, 9, 0, tzinfo=UTC)


def wipe() -> None:
    with session_scope() as session:
        for table in ("site_history", "watches", "project_cards", "jobs", "runs", "sites"):
            session.execute(text(f"DELETE FROM {table}"))
        session.execute(text("DELETE FROM users WHERE email = 'w@example.org'"))


@pytest.fixture(autouse=True)
def seeded(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    # The fixtures lie near Warsaw: score them without its area zone, as the search that wrote them did.
    monkeypatch.setattr("dclh_pipeline.deepen.load_scoring", lambda: CFG)
    monkeypatch.setattr("dclh_pipeline.scoring.rating.load_scoring", lambda: CFG)
    monkeypatch.setattr("dclh_pipeline.scoring.run.load_scoring", lambda: CFG)
    wipe()
    with session_scope() as session:
        write_sites(
            session, score_candidates(parcel_sites(), layers(), CFG), scored_at=SCORED_AT, powiat=POWIAT
        )
        session.execute(text("DELETE FROM site_history"))  # the seeding's "new" events are not the test's
    yield
    wipe()


def stored(site_id: str) -> dict[str, Any]:
    with session_scope() as session:
        row = session.execute(
            text(
                "SELECT score, verdict_built, verdict_container, excluded, detail FROM sites WHERE site_id = :s"
            ),
            {"s": site_id},
        ).one()
    return {
        "score": row.score,
        "built": row.verdict_built,
        "container": row.verdict_container,
        "excluded": row.excluded,
        "detail": row.detail,
    }


def kept_ids() -> list[str]:
    with session_scope() as session:
        return list(
            session.scalars(text("SELECT site_id FROM sites WHERE NOT excluded ORDER BY score DESC, site_id"))
        )


def fake_sampler(
    *, soil_pct: float | None = 45.0, kimpzp: ZoningKind | None = None, asked: list[str] | None = None
):  # type: ignore[no-untyped-def]
    def sample(sites: list[Site], plan_sites: list[Site]) -> Level2Sample:
        if asked is not None:
            asked.extend(s.site_id for s in sites)
        soil = (
            {}
            if soil_pct is None
            else {s.site_id: Fact(soil_pct, "kiug", AS_OF, Confidence.ESTIMATED) for s in sites}
        )
        zones = () if kimpzp is None else tuple((kimpzp, s.geom) for s in plan_sites)
        return Level2Sample(
            soil,
            ZoningLayer("kimpzp", AS_OF, zones, Confidence.ESTIMATED),
            {"parcel": 3},
            {"ok": 1},
            outcomes={
                "kiug": {s.site_id: Outcome.NO_COVERAGE if soil_pct is None else Outcome.OK for s in sites},
                "kimpzp": {s.site_id: Outcome.OK for s in plan_sites},
            },
        )

    return sample


def test_deepen_patches_the_two_facts_in_place_and_stamps_the_site() -> None:
    [site_id] = kept_ids()[:1]
    before = stored(site_id)
    assert before["detail"].get("soil_class_iii_pct") is None
    assert before["detail"]["depth"] == 1

    summary = run_deepen({"site_ids": [site_id]}, sampler=fake_sampler(soil_pct=45.0))

    after = stored(site_id)
    assert summary["deepened"] == 1 and summary["remaining"] == 0
    assert after["detail"]["depth"] == 2 and after["detail"]["deepened_at"]
    soil = after["detail"]["features"]["soil_class_iii_pct"]
    assert soil["value"] == 45.0 and soil["source_id"] == "kiug" and soil["confidence"] == "estimated"
    # More than 30% class III costs points, and the rest of the site is as it was.
    assert after["score"] < before["score"]
    assert after["detail"]["features"]["area_ha"] == before["detail"]["features"]["area_ha"]


def test_a_kimpzp_plan_replaces_the_zoning_and_unanswered_sites_keep_theirs() -> None:
    a, b = kept_ids()[:2]
    # The sampler answers a plan for every site it is given; asking for one site leaves the other untouched.
    run_deepen({"site_ids": [a]}, sampler=fake_sampler(soil_pct=None, kimpzp=ZoningKind.MPZP_PRODUCTION))
    zoning = stored(a)["detail"]["features"]["zoning"]
    assert (zoning["value"], zoning["source_id"]) == ("mpzp_production", "kimpzp")
    assert stored(b)["detail"]["features"]["zoning"]["source_id"] == "ru"
    assert stored(b)["detail"]["depth"] == 1
    # No plan answered: the RU zoning stays, but the site counts as asked.
    run_deepen({"site_ids": [b]}, sampler=fake_sampler(soil_pct=None, kimpzp=None))
    assert stored(b)["detail"]["features"]["zoning"]["source_id"] == "ru"
    assert stored(b)["detail"]["depth"] == 2


def test_a_changed_verdict_is_written_to_site_history() -> None:
    [site_id] = kept_ids()[:1]
    before = stored(site_id)
    run_deepen({"site_ids": [site_id]}, sampler=fake_sampler(soil_pct=90.0, kimpzp=ZoningKind.OTHER))
    after = stored(site_id)
    with session_scope() as session:
        events = session.execute(
            text("SELECT event, prev_score, score, prev_verdict_built, verdict_built FROM site_history")
        ).all()
    assert (after["score"], after["built"]) != (before["score"], before["built"])
    assert [(e.event, e.prev_score, e.score) for e in events] == [
        ("changed", before["score"], after["score"])
    ]
    assert (events[0].prev_verdict_built, events[0].verdict_built) == (before["built"], after["built"])


def test_nothing_changes_for_other_sites_and_no_history_without_a_change() -> None:
    ids = kept_ids()
    other = stored(ids[-1])
    run_deepen({"site_ids": [ids[0]]}, sampler=fake_sampler(soil_pct=None, kimpzp=None))
    assert stored(ids[-1]) == other
    with session_scope() as session:
        assert session.execute(text("SELECT count(*) FROM site_history")).scalar_one() == 0


def test_qualifying_sites_by_score_verdict_age_watch_and_project() -> None:
    now = datetime.now(UTC)
    with session_scope() as session:
        ids = kept_ids()
        session.execute(
            text("UPDATE sites SET score = 80, verdict_built = 'green' WHERE site_id = :s"), {"s": ids[0]}
        )
        session.execute(
            text("UPDATE sites SET score = 30, verdict_built = 'green' WHERE site_id = :s"), {"s": ids[1]}
        )
        assert qualifying_site_ids(session, powiat=POWIAT) == [ids[0]]  # 30 < funnel.min_score
        # Red in every profile does not qualify at any score.
        session.execute(
            text(
                "UPDATE sites SET verdict_built = 'red', verdict_container = 'red', verdict_pse100 = 'red' WHERE site_id = :s"
            ),
            {"s": ids[0]},
        )
        assert qualifying_site_ids(session, powiat=POWIAT) == []
        # A watched site qualifies whatever it scores; so does a project that is not rejected.
        session.execute(
            text("INSERT INTO users (email, role, password_hash) VALUES ('w@example.org', 'member', 'x')")
        )
        uid = session.scalar(text("SELECT id FROM users WHERE email = 'w@example.org'"))
        session.execute(
            text("INSERT INTO watches (user_id, site_id) VALUES (:u, :s)"), {"u": uid, "s": ids[1]}
        )
        assert qualifying_site_ids(session, powiat=POWIAT) == [ids[1]]
        session.execute(
            text("INSERT INTO project_cards (site_id, stage) VALUES (:s, 'rejected')"), {"s": ids[0]}
        )
        assert qualifying_site_ids(session, powiat=POWIAT) == [ids[1]]
        session.execute(text("UPDATE project_cards SET stage = 'analysis'"))
        assert sorted(qualifying_site_ids(session, powiat=POWIAT)) == sorted(ids[:2])
        assert qualifying_site_ids(session, powiat="9999") == []
        # Deepened a week ago: skipped; 200 days ago: due again.
        stamp = lambda d: (now - timedelta(days=d)).isoformat()  # noqa: E731
        for days, expected in ((7, ids[:2][:0]), (200, ids[:2])):
            session.execute(
                text(
                    "UPDATE sites SET detail = jsonb_set(detail, '{deepened_at}', to_jsonb(CAST(:d AS text)))"
                ),
                {"d": stamp(days)},
            )
            assert sorted(qualifying_site_ids(session, powiat=POWIAT)) == sorted(expected)


def test_a_powiat_job_deepens_only_the_qualifying_sites_most_valuable_first() -> None:
    asked: list[str] = []
    with session_scope() as session:
        ids = kept_ids()
        session.execute(text("UPDATE sites SET score = 60, verdict_built = 'green'"))
        session.execute(text("UPDATE sites SET score = 90 WHERE site_id = :s"), {"s": ids[-1]})
        session.execute(text("UPDATE sites SET score = 10 WHERE site_id = :s"), {"s": ids[0]})
    summary = run_deepen({"powiat": POWIAT}, sampler=fake_sampler(asked=asked))
    assert summary["requested"] == len(kept_ids()) - 1
    assert asked[0] == ids[-1] and ids[0] not in asked


def test_a_closed_night_window_stops_before_the_first_chunk() -> None:
    [site_id] = kept_ids()[:1]
    past = (datetime.now(UTC) - timedelta(minutes=1)).isoformat()
    summary = run_deepen({"site_ids": [site_id], "not_after": past}, sampler=fake_sampler())
    assert summary["deepened"] == 0 and summary["stopped_before"]
    assert stored(site_id)["detail"]["depth"] == 1


def test_a_failing_sampler_marks_nothing_and_the_job_gives_up_after_two_chunks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import dclh_pipeline.deepen as deepen

    monkeypatch.setattr(deepen, "CHUNK", 1)
    ids = kept_ids()
    assert len(ids) >= 2

    def down(sites: list[Site], plan_sites: list[Site]) -> Level2Sample:
        raise ConnectionError("KIUG is down")

    with pytest.raises(RuntimeError, match="2 failed chunks"):
        run_deepen({"site_ids": ids}, sampler=down)
    assert all(stored(i)["detail"]["depth"] == 1 for i in ids)


def test_a_chunk_where_kiug_mostly_failed_is_not_stamped() -> None:
    [site_id] = kept_ids()[:1]

    def mostly_errors(sites: list[Site], plan_sites: list[Site]) -> Level2Sample:
        return Level2Sample({}, None, {"error": 4, "parcel": 1})

    summary = run_deepen({"site_ids": [site_id]}, sampler=mostly_errors)
    assert summary["deepened"] == 0 and summary["chunks_failed"] == 1 and summary["remaining"] == 1
    assert stored(site_id)["detail"]["depth"] == 1


def reseach(candidates: list[Site]) -> None:
    with session_scope() as session:
        write_sites(session, score_candidates(candidates, layers(), CFG), scored_at=SCORED_AT, powiat=POWIAT)


def test_a_re_search_keeps_level_2_of_an_unchanged_site_and_drops_it_for_a_changed_one() -> None:
    a, b = kept_ids()[:2]
    run_deepen({"site_ids": [a, b]}, sampler=fake_sampler(soil_pct=45.0, kimpzp=ZoningKind.MPZP_PRODUCTION))
    deepened = stored(a)
    reseach(parcel_sites())  # a deferred search: no soil, no KIMPZP in the new rows

    again = stored(a)
    assert (
        again["detail"]["depth"] == 2 and again["detail"]["deepened_at"] == deepened["detail"]["deepened_at"]
    )
    feats = again["detail"]["features"]
    assert feats["soil_class_iii_pct"]["value"] == 45.0
    assert (feats["zoning"]["value"], feats["zoning"]["source_id"]) == ("mpzp_production", "kimpzp")
    assert again["score"] == deepened["score"]  # rescored with the carried facts, as the deepening scored it

    # The same parcels cut differently make a new site_id: different land keeps nothing.
    changed = parcel_sites()[:1]
    changed_geom: BaseGeometry = changed[0].geom.buffer(-5)
    changed[0] = Site(**{**changed[0].__dict__, "site_id": "other-id", "geom": changed_geom})
    reseach(changed)
    fresh = stored("other-id")
    assert fresh["detail"]["depth"] == 1 and fresh["detail"]["features"].get("soil_class_iii_pct") is None


def test_a_search_that_sampled_the_site_wins_over_the_old_facts() -> None:

    a = kept_ids()[0]
    run_deepen({"site_ids": [a]}, sampler=fake_sampler(soil_pct=45.0))
    fresh = [replace(s, depth=2) for s in score_candidates(parcel_sites(), layers(), CFG)]
    with session_scope() as session:
        write_sites(session, fresh, scored_at=SCORED_AT + timedelta(days=1), powiat=POWIAT)
    assert (
        stored(a)["detail"]["features"].get("soil_class_iii_pct") is None
    )  # the search's answer, not the old


def test_an_all_job_deepens_the_qualifying_sites_of_every_powiat_best_score_first(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("dclh_pipeline.deepen.CHUNK", 1)  # the order holds between chunks
    moved = Site(**{**parcel_sites()[0].__dict__, "site_id": "site-in-another-powiat"})
    other = score_candidates([moved], layers(), CFG)
    with session_scope() as session:
        write_sites(session, other, scored_at=SCORED_AT, powiat="1422")
    with session_scope() as session:
        session.execute(text("UPDATE sites SET score = 70, verdict_built = 'green' WHERE NOT excluded"))
        session.execute(text("UPDATE sites SET score = 95 WHERE powiat = '1422'"))
    asked: list[str] = []
    summary = run_deepen({"all": True}, sampler=fake_sampler(asked=asked))
    assert summary["requested"] == summary["deepened"] == len(kept_ids())
    with session_scope() as session:
        first = session.scalar(text("SELECT powiat FROM sites WHERE site_id = :s"), {"s": asked[0]})
    assert first == "1422"


def test_a_deepened_site_outside_the_search_area_stays_hidden() -> None:
    site_id = kept_ids()[0]
    with session_scope() as session:
        assert hide_sites_outside_aoi(session, {POWIAT}) > 0
        apply_sample(
            session,
            Level2Sample({}, None, outcomes={"kiug": {site_id: Outcome.NO_COVERAGE}}),
            [site_id],
            SCORED_AT,
        )
    row = stored(site_id)
    assert row["excluded"] is True and row["detail"]["depth"] == 2
    assert [e["key"] for e in row["detail"]["score"]["exclusions"]].count("outside_aoi") == 1


def test_rescore_all_redoes_the_verdicts_too_and_a_rerun_writes_nothing() -> None:
    site_id = kept_ids()[0]
    before = stored(site_id)
    with session_scope() as session:
        session.execute(
            text(
                "UPDATE sites SET verdict_built = 'red', score = 1, "
                "profiles = jsonb_set(profiles, '{built,category}', '\"red\"') WHERE site_id = :s"
            ),
            {"s": site_id},
        )
    dry = rescore_all(dry_run=True)
    assert dry.written >= 1 and stored(site_id)["score"] == 1  # nothing stored
    assert sum(dry.verdicts_before.values()) == sum(dry.verdicts_after.values())
    rescore_all(dry_run=False)
    after = stored(site_id)
    assert (after["score"], after["built"]) == (pytest.approx(before["score"]), before["built"])
    assert rescore_all(dry_run=False).written == 0


def test_deepening_keeps_a_confirmed_built_up_site_held() -> None:
    a = kept_ids()[0]
    with session_scope() as session:
        session.execute(
            text(
                "INSERT INTO site_feedback (site_id, reason, snapshot, status, resolved_at) "
                "SELECT site_id, 'built_up', jsonb_build_object('parcel_ids', parcel_ids, 'area_ha', area_ha, "
                "'teryt', powiat), 'confirmed', now() FROM sites WHERE site_id = :s"
            ),
            {"s": a},
        )
        assert built_up.sync(session) == 1
    try:
        run_deepen({"site_ids": [a]}, sampler=fake_sampler(soil_pct=45.0))
        after = stored(a)
        assert after["detail"]["depth"] == 2  # the new facts are stored
        assert (after["score"], after["excluded"], after["built"]) == (0, True, "red")
    finally:
        with session_scope() as session:
            session.execute(text("DELETE FROM site_feedback"))


# --- what came of asking, per service --------------------


def answering(soil: Outcome, plan: Outcome, asked: dict[str, list[str]] | None = None):  # type: ignore[no-untyped-def]
    def sample(soil_sites: list[Site], plan_sites: list[Site]) -> Level2Sample:
        if asked is not None:
            asked["kiug"], asked["kimpzp"] = [s.site_id for s in soil_sites], [s.site_id for s in plan_sites]
        got = soil in (Outcome.OK, Outcome.PARTIAL)
        return Level2Sample(
            {s.site_id: Fact(10.0, "kiug", AS_OF, Confidence.ESTIMATED) for s in soil_sites} if got else {},
            None,
            outcomes={
                "kiug": {s.site_id: soil for s in soil_sites},
                "kimpzp": {s.site_id: plan for s in plan_sites},
            },
        )

    return sample


def qualify(site_id: str, now: datetime) -> bool:
    with session_scope() as session:
        session.execute(
            text("UPDATE sites SET score = 80, verdict_built = 'yellow' WHERE site_id = :s"), {"s": site_id}
        )
        return site_id in qualifying_site_ids(session, powiat=POWIAT, now=now)


def test_a_failed_service_gets_no_success_date_and_is_asked_again_alone() -> None:
    [site_id] = kept_ids()[:1]
    now = datetime.now(UTC)
    run_deepen({"site_ids": [site_id]}, sampler=answering(Outcome.ERROR, Outcome.OK))
    detail = stored(site_id)["detail"]
    assert detail["level2"]["kiug"]["ok_at"] is None and detail["level2"]["kiug"]["asked_at"]
    assert detail["level2"]["kimpzp"]["ok_at"] is not None
    assert detail["depth"] == 2 and "deepened_at" not in detail
    assert not qualify(site_id, now + timedelta(days=1))  # not every night
    assert qualify(site_id, now + timedelta(days=4))

    with session_scope() as session:  # four days later
        session.execute(
            text(
                "UPDATE sites SET detail = jsonb_set(detail, '{level2,kiug,asked_at}', "
                "to_jsonb(CAST(:d AS text))) WHERE site_id = :s"
            ),
            {"d": (now - timedelta(days=4)).isoformat(), "s": site_id},
        )
    asked: dict[str, list[str]] = {}
    run_deepen({"site_ids": [site_id]}, sampler=answering(Outcome.OK, Outcome.ERROR, asked))
    assert asked == {"kiug": [site_id], "kimpzp": []}
    detail = stored(site_id)["detail"]
    assert detail["features"]["soil_class_iii_pct"]["value"] == 10.0
    assert detail["level2"]["kimpzp"]["outcome"] == "ok"  # not asked, so nothing moved
    assert detail["deepened_at"]
    assert not qualify(site_id, now + timedelta(days=100)) and qualify(site_id, now + timedelta(days=181))


def test_a_timeout_on_both_services_leaves_the_site_at_level_1() -> None:
    [site_id] = kept_ids()[:1]
    before = stored(site_id)
    run_deepen({"site_ids": [site_id]}, sampler=answering(Outcome.ERROR, Outcome.ERROR))
    after = stored(site_id)
    assert after["detail"]["depth"] == 1 and "deepened_at" not in after["detail"]
    assert after["score"] == before["score"]


def test_a_later_failure_keeps_the_old_data_and_its_date() -> None:
    [site_id] = kept_ids()[:1]
    run_deepen({"site_ids": [site_id]}, sampler=answering(Outcome.OK, Outcome.OK))
    first = stored(site_id)["detail"]
    run_deepen({"site_ids": [site_id]}, sampler=answering(Outcome.ERROR, Outcome.OK))
    second = stored(site_id)["detail"]
    assert second["features"]["soil_class_iii_pct"] == first["features"]["soil_class_iii_pct"]
    assert second["level2"]["kiug"]["ok_at"] == first["level2"]["kiug"]["ok_at"]
    assert second["deepened_at"] == first["deepened_at"]


def test_land_nobody_publishes_soil_for_is_not_asked_again_every_few_days() -> None:
    [site_id] = kept_ids()[:1]
    run_deepen({"site_ids": [site_id]}, sampler=answering(Outcome.NO_COVERAGE, Outcome.UNREADABLE))
    now = datetime.now(UTC)
    assert stored(site_id)["detail"]["deepened_at"]
    assert not qualify(site_id, now + timedelta(days=30)) and qualify(site_id, now + timedelta(days=181))


def test_a_re_search_keeps_the_record_of_a_failure() -> None:
    [site_id] = kept_ids()[:1]
    run_deepen({"site_ids": [site_id]}, sampler=answering(Outcome.ERROR, Outcome.OK))
    before = stored(site_id)["detail"]
    reseach(parcel_sites())
    after = stored(site_id)["detail"]
    assert after["level2"] == before["level2"] and "deepened_at" not in after


def test_a_site_from_before_the_record_is_due_for_both_services() -> None:
    now = datetime.now(UTC)
    fresh, retry = now - timedelta(days=180), now - timedelta(days=3)
    kiug = {"soil_class_iii_pct": {"source_id": "kiug", "as_of": now.isoformat()}}
    assert due_layers({"features": kiug}, fresh, retry) == ()  # no `depth`: sampled by an old search
    assert due_layers({"features": {}}, fresh, retry) == ("kiug", "kimpzp")
    old = {"depth": 2, "deepened_at": (now - timedelta(days=200)).isoformat()}
    assert due_layers(old, fresh, retry) == ("kiug", "kimpzp")
