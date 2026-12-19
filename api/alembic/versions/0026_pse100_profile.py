"""Third investor profile "Kampus PSE 100+" and the two nearest PSE stations of each site (PLAN.md E5).

`node_km` is the distance to the nearest PSE 220/400 kV station (`node_osm_id`, 0024); `node2_osm_id` and
`node2_km` are the second nearest, a distinct station. "Two independent lines" of the PSE 100+ mode means two
independent stations in range (owner, 19.12.2026), so the profile verdict reads these columns. `verdict_pse100`
repeats the category of `profiles -> 'pse100'` so the list can filter on it; NULL until `dclh backfill-node-id`
and `dclh reprofile` have run. Nullable columns without a default are added instantly (no table rewrite).

Revision ID: 0026
Revises: 0025
Create Date: 2026-12-19
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0026"
down_revision: str | None = "0025"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE sites
            ADD COLUMN node_km double precision,
            ADD COLUMN node2_osm_id bigint,
            ADD COLUMN node2_km double precision,
            ADD COLUMN verdict_pse100 text
        """
    )
    op.execute("CREATE INDEX sites_verdict_pse100_ix ON sites (verdict_pse100)")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS sites_verdict_pse100_ix")
    op.execute(
        "ALTER TABLE sites DROP COLUMN IF EXISTS node_km, DROP COLUMN IF EXISTS node2_osm_id, "
        "DROP COLUMN IF EXISTS node2_km, DROP COLUMN IF EXISTS verdict_pse100"
    )
