"""Offline fixture for the disposable Compose stack. Run only after empty-state checks."""

from datetime import UTC, datetime

from sqlalchemy import text

from dclh_pipeline.db import session_scope
from dclh_pipeline.scoring.run import score_candidates, write_sites
from tests.unit.test_scoring_run import CFG, X0, Y0, layers, parcel_sites


def seed() -> None:
    with session_scope() as session:
        if session.scalar(text("SELECT current_database()")) != "dclh_qa_test":
            raise RuntimeError("Only the disposable dclh_qa_test database is supported")
        if session.scalar(text("SELECT EXISTS (SELECT FROM sites) OR EXISTS (SELECT FROM substations)")):
            raise RuntimeError("Expected an empty test database")

        session.execute(
            text(
                """INSERT INTO substations (osm_id, name, operator, cls, confidence, station_class, voltages, geom)
                SELECT id, 'Stacja testowa ' || id, 'PSE', 'NODE_220_400', 'estimated',
                       'operator_gpz', '{400000,220000}', ST_SetSRID(ST_MakePoint(:x + dx, :y), 2180)
                FROM (VALUES (9001, 10000), (9002, -12000)) AS stations(id, dx)"""
            ),
            {"x": X0, "y": Y0},
        )
        scored = score_candidates(parcel_sites(), layers(), CFG)
        write_sites(session, scored, scored_at=datetime(2026, 10, 10, tzinfo=UTC), powiat="1421")
        rows = session.execute(
            text(
                """SELECT area_ha, excluded, score, node_osm_id, node2_osm_id,
                          ST_IsValid(geom) AND ST_SRID(geom) = 2180 AS valid
                   FROM sites ORDER BY area_ha"""
            )
        ).all()
        if [(r.area_ha, r.excluded) for r in rows] != [(4, True), (15, False), (32, False)]:
            raise RuntimeError("Unexpected parcel areas or flood exclusion")
        if not all(r.valid and r.node_osm_id == 9001 and r.node2_osm_id == 9002 for r in rows):
            raise RuntimeError("Invalid geometry or station links")
        if rows[2].score <= rows[1].score:
            raise RuntimeError("Expected the site near the grid to outrank the distant site")


if __name__ == "__main__":
    seed()
