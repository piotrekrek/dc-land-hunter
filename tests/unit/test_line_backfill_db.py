"""`dclh backfill-lines` against a real PostGIS database: the stored line count follows today's rule."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from sqlalchemy import text

from dclh_pipeline import line_backfill
from dclh_pipeline.db import session_scope
from dclh_pipeline.line_backfill import backfill_lines
from dclh_pipeline.scoring.run import score_candidates, write_sites
from tests.unit.test_backfill_db import AS_OF
from tests.unit.test_scoring_run import CFG, layers, parcel_sites

pytestmark = [pytest.mark.db, pytest.mark.usefixtures("migrated_db")]

COUNT = "detail -> 'features' -> 'independent_110_lines_near' ->> 'value'"


@pytest.fixture
def stale(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[int]]:
    """Three searched sites; the first then gets the way count an old search stored. Yields the right counts."""
    monkeypatch.setattr(line_backfill, "load_grid", lambda: layers().grid)
    with session_scope() as session:
        session.execute(text("DELETE FROM sites"))
        write_sites(session, score_candidates(parcel_sites(), layers(), CFG), scored_at=AS_OF, powiat="1421")
    right = _counts()
    with session_scope() as session:
        session.execute(
            text(
                "UPDATE sites SET detail = jsonb_set(detail, '{features,independent_110_lines_near,value}', '65')"
                " WHERE site_id = (SELECT min(site_id) FROM sites)"
            )
        )
    yield right
    with session_scope() as session:
        session.execute(text("DELETE FROM sites"))


def _counts() -> list[int]:
    with session_scope() as session:
        rows = session.execute(text(f"SELECT {COUNT} FROM sites ORDER BY site_id")).scalars()
        return [int(n) for n in rows]


def test_dry_run_reports_and_writes_nothing(stale: list[int]) -> None:
    st = backfill_lines(dry_run=True)
    assert (st.sites, st.written, st.max_before, st.max_after) == (3, 1, 65, max(stale))
    assert _counts() == [65, *stale[1:]]


def test_only_the_stale_count_is_rewritten_and_a_rerun_writes_nothing(stale: list[int]) -> None:
    st = backfill_lines(dry_run=False)
    assert (st.written, st.gained_n1, st.lost_n1) == (1, 0, int(stale[0] < 2))
    assert _counts() == stale
    assert backfill_lines(dry_run=False).written == 0
