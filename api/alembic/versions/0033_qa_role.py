"""A read-only role for the QA reports, and a view of the jobs without payloads and e-mail addresses.

`dclh_qa` cannot log in. The report code switches to it inside a read-only transaction (`qa/common.py`), so a
mistake there cannot read users, sessions, notes or parcel ids, and cannot write. A role belongs to the whole
server, not to one database: it may exist already, and the downgrade only takes this database's grants back.

Revision ID: 0033
Revises: 0032
Create Date: 2026-12-29
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0033"
down_revision: str | None = "0032"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Everything but parcel_ids, zone_id, map_x and map_y.
SITES = (
    "site_id, area_ha, compactness, estimated_mw, score, upside_score, completeness, excluded, grid_badge, "
    "large_campus, split_suggested, flags, detail, scored_at, geom, powiat, profiles, verdict_built, "
    "verdict_container, verdict_pse100, kind, grid60, dist_node_km, node_osm_id, node_km, node2_osm_id, "
    "node2_km, built_up_confirmed"
)
TABLES = "admin_units, aoi, alembic_version, lines, search_runs, site_history, substations, qa_jobs"


def upgrade() -> None:
    op.execute(
        """
        DO $$ BEGIN
            CREATE ROLE dclh_qa NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION;
        EXCEPTION WHEN duplicate_object OR unique_violation THEN NULL;
        END $$
        """
    )
    op.execute(
        """
        CREATE VIEW qa_jobs AS
        SELECT j.id, j.kind, j.status, j.created_at, j.started_at, j.finished_at, j.error, r.summary,
               CASE WHEN j.kind IN ('search', 'import_rcn') THEN j.payload->>'powiat' END AS powiat
        FROM jobs j LEFT JOIN runs r ON r.id = j.run_id
        """
    )
    op.execute("GRANT USAGE ON SCHEMA public TO dclh_qa")
    op.execute(f"GRANT SELECT ON {TABLES} TO dclh_qa")
    op.execute(f"GRANT SELECT ({SITES}) ON sites TO dclh_qa")


def downgrade() -> None:
    op.execute(f"REVOKE SELECT ({SITES}) ON sites FROM dclh_qa")
    op.execute(f"REVOKE SELECT ON {TABLES} FROM dclh_qa")
    op.execute("REVOKE USAGE ON SCHEMA public FROM dclh_qa")
    op.execute("DROP VIEW IF EXISTS qa_jobs")
