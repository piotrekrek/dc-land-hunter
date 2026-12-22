"""A search asked for by a person is claimed before the night's planned jobs."""

from __future__ import annotations

import pytest

from dclh_pipeline.db import session_scope
from dclh_pipeline.jobs import claim_next, enqueue

pytestmark = pytest.mark.usefixtures("migrated_db")


def test_jobs_without_a_night_deadline_are_claimed_first() -> None:
    kinds = ["search"]
    with session_scope() as session:
        planned = enqueue(session, "search", {"powiat": "0201", "not_after": "2026-12-23T06:00:00+00:00"}).id
        manual = enqueue(session, "search", {"powiat": "0202"}).id
        claimed = [job.id for _ in range(2) if (job := claim_next(session, kinds)) is not None]
        assert claimed == [manual, planned]
        session.rollback()
