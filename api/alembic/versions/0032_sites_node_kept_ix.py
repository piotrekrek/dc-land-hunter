"""Covering index for the PSE station list: the kept standard sites by their nearest station.

`GET /api/stations` counts and ranks the sites of every station. Without this it read about 25 000 table pages
for a table of 170 000 test sites, which is slow whenever they are not in memory. The index holds every column
the counting needs, so Postgres reads only the index: 0.2 s → 0.1 s warm, and no table pages.

Revision ID: 0032
Revises: 0031
Create Date: 2026-12-22
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0032"
down_revision: str | None = "0031"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # The database container has too little shared memory for a parallel index build.
    op.execute("SET LOCAL max_parallel_maintenance_workers = 0")
    op.execute(
        "CREATE INDEX sites_node_kept_ix ON sites (node_osm_id)"
        " INCLUDE (estimated_mw, node_km, node2_km, area_ha, score, verdict_pse100, site_id)"
        " WHERE kind = 'standard' AND NOT excluded"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS sites_node_kept_ix")
