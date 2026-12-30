"""Exercise the reversible station index on real scored rows in the opt-in test database."""

from datetime import UTC, datetime

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from dclh_pipeline.db import session_scope
from dclh_pipeline.scoring.run import score_candidates, write_sites
from tests.conftest import ALEMBIC_INI, ensure_safe_test_database, opt_in_database_url
from tests.unit.test_scoring_run import CFG, layers, parcel_sites

pytestmark = pytest.mark.db


def snapshot() -> list:
    with session_scope() as session:
        return session.execute(
            text(
                """SELECT site_id, parcel_ids, score, excluded, detail, profiles, ST_AsEWKB(geom),
                          ST_IsValid(geom) AND ST_SRID(geom) = 2180 AS valid
                   FROM sites ORDER BY site_id"""
            )
        ).all()


def check_index(expected: bool) -> None:
    with session_scope() as session:
        assert session.scalar(text("SELECT to_regclass('sites_node_kept_ix') IS NOT NULL")) is expected


def test_station_index_recovers_from_lock_timeout_and_preserves_scored_sites(monkeypatch) -> None:
    ensure_safe_test_database(opt_in_database_url())
    cfg = Config(str(ALEMBIC_INI))
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")  # today's writer needs today's columns; the rows then go back to 0031
    try:
        with session_scope() as session:
            write_sites(
                session,
                score_candidates(parcel_sites(), layers(), CFG),
                scored_at=datetime(2026, 10, 10, tzinfo=UTC),
                powiat="1421",
            )
        command.downgrade(cfg, "0031")
        before = snapshot()
        assert len(before) == 3 and all(row.valid for row in before)
        check_index(False)

        # A writer conflicts with non-concurrent CREATE INDEX. Bound the wait on Alembic's own connection.
        with session_scope() as writer, monkeypatch.context() as env:
            writer.execute(text("LOCK TABLE sites IN ROW EXCLUSIVE MODE"))
            env.setenv("PGOPTIONS", "-c lock_timeout=300ms -c statement_timeout=5s")
            with pytest.raises(OperationalError) as failure:
                command.upgrade(cfg, "0032")
            assert failure.value.orig.sqlstate == "55P03"
        check_index(False)
        assert snapshot() == before

        for revision, expected in [("0032", True), ("0031", False), ("0032", True)]:
            migrate = command.upgrade if expected else command.downgrade
            migrate(cfg, revision)
            check_index(expected)
            assert snapshot() == before
    finally:
        with session_scope() as session:
            session.execute(text("DELETE FROM sites WHERE powiat = '1421'"))
        command.upgrade(cfg, "head")


def test_interrupted_replacement_preserves_the_previous_search(migrated_db: None) -> None:
    scored = score_candidates(parcel_sites(), layers(), CFG)
    when = datetime(2026, 10, 10, tzinfo=UTC)
    try:
        with session_scope() as session:
            write_sites(session, scored, scored_at=when, powiat="1421")
        before = snapshot()
        assert len(before) == 3
        with pytest.raises(RuntimeError, match="worker stopped"), session_scope() as session:
            write_sites(session, scored[:1], scored_at=when, powiat="1421")
            assert session.scalar(text("SELECT count(*) FROM sites")) == 1
            raise RuntimeError("worker stopped before commit")
        assert snapshot() == before
        with session_scope() as session:
            write_sites(session, scored[:1], scored_at=when, powiat="1421")
        assert len(snapshot()) == 1
    finally:
        with session_scope() as session:
            session.execute(text("DELETE FROM sites WHERE powiat = '1421'"))
