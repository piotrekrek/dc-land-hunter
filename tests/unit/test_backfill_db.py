"""`backfill_fact` (`dclh backfill-rail`) against a real PostGIS database: one fact filled, nothing else moves."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from sqlalchemy import text

from dclh_pipeline.backfill import backfill_fact, merge_facts
from dclh_pipeline.db import session_scope
from dclh_pipeline.model.provenance import Confidence
from dclh_pipeline.scoring.run import score_candidates, write_sites
from dclh_pipeline.scoring.types import Fact
from tests.unit.test_scoring_run import CFG, layers, parcel_sites

pytestmark = [pytest.mark.db, pytest.mark.usefixtures("migrated_db")]

AS_OF = datetime(2026, 12, 1, tzinfo=UTC)


@pytest.fixture
def seeded() -> Iterator[None]:
    with session_scope() as session:
        session.execute(text("DELETE FROM sites"))
        write_sites(session, score_candidates(parcel_sites(), layers(), CFG), scored_at=AS_OF, powiat="1421")
    yield
    with session_scope() as session:
        session.execute(text("DELETE FROM sites"))


def _rail(_geom: object) -> Fact[float]:
    return Fact(2.345, "osm_power", AS_OF, Confidence.ESTIMATED)


def _stored() -> list[tuple[object, float, object]]:
    with session_scope() as session:
        return [
            tuple(r)
            for r in session.execute(
                text(
                    "SELECT detail -> 'features' -> 'dist_rail_km', score, detail -> 'score' FROM sites ORDER BY site_id"
                )
            ).all()
        ]


def test_dry_run_writes_nothing(seeded: None) -> None:
    before = _stored()
    st = backfill_fact("dist_rail_km", _rail, dry_run=True)
    assert (st.sites, st.written) == (3, 3)
    assert _stored() == before


def test_fills_the_fact_keeps_the_score_and_a_rerun_writes_nothing(seeded: None) -> None:
    before = _stored()
    assert all(rail is None for rail, _, _ in before)
    st = backfill_fact("dist_rail_km", _rail)
    assert (st.sites, st.written, st.missing) == (3, 3, 0)
    after = _stored()
    for (_, score_a, detail_a), (rail, score_b, detail_b) in zip(before, after, strict=True):
        assert rail == {
            "value": 2.345,
            "source_id": "osm_power",
            "as_of": AS_OF.isoformat(),
            "confidence": "estimated",
        }
        assert (score_a, detail_a) == (score_b, detail_b)
    assert backfill_fact("dist_rail_km", _rail).written == 0


def test_unknown_feature_is_refused() -> None:
    with pytest.raises(ValueError, match="unknown feature"):
        backfill_fact("dist_to_the_moon_km", _rail)


def test_one_powiat_only_and_an_empty_patch_writes_nothing(seeded: None) -> None:
    everything = merge_facts(lambda stored, geom: {}, dry_run=False)
    assert (everything.sites, everything.written) == (3, 0)
    assert merge_facts(lambda stored, geom: {"x": 1}, dry_run=False, powiat="0000").sites == 0
