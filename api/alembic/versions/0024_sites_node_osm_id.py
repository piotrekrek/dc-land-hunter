"""Nearest PSE 220/400 kV station of each site, for the station-first view (PLAN.md E1, "PSE 100+").

`node_osm_id` is the OSM id of the nearest `substations` row with `cls = 'NODE_220_400'` and
`station_class = 'operator_gpz'`, at any distance. It sits next to `dist_node_km` (0022), which measures the nearest
node of any class. The search writes it (`scoring/run.py`); `dclh backfill-node-id` fills the stored sites in
batches (no rescore). A nullable column without a default is added instantly (no table rewrite).

Revision ID: 0024
Revises: 0023
Create Date: 2026-12-18
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0024"
down_revision: str | None = "0023"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TABLE sites ADD COLUMN node_osm_id bigint")
    op.execute("CREATE INDEX sites_node_osm_ix ON sites (node_osm_id) WHERE kind = 'standard'")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS sites_node_osm_ix")
    op.execute("ALTER TABLE sites DROP COLUMN IF EXISTS node_osm_id")
