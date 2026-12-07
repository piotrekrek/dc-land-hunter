"""Distance to the nearest 220/400 kV node as a column, for the `max_node_km` filter (PLAN.md C2).

The value lives in `detail -> 'features' -> 'dist_node_220_400_km' ->> 'value'`. Reading it from the JSON means
de-TOASTing every row's detail: on production data (December 2026) a count of the kept sites within 15 km took
12,7 s, and an expression index did not help (the planner kept the list indexes and read the JSON per row).

So the number gets a plain column, written by the search (`scoring/run.py`) next to the detail. Why not a stored
generated column: adding one rewrites the whole table with its TOAST (3,4 GB), more than the VPS disk had free.
A nullable column without a default is added instantly; the backfill updates only the `standard` rows (the only
ones a list shows, about 95k), and small plots get the value on their powiat's next search. A missing fact gives
NULL, which the filter drops.

`sites_list_node_ix` serves the count with the default filters, like `sites_list_ix` (0017).

Revision ID: 0022
Revises: 0021
Create Date: 2026-12-07
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0022"
down_revision: str | None = "0021"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

BACKFILL = (
    "UPDATE sites SET dist_node_km = (detail -> 'features' -> 'dist_node_220_400_km' ->> 'value')::double precision"
    " WHERE kind = 'standard'"
)


def upgrade() -> None:
    op.execute("ALTER TABLE sites ADD COLUMN dist_node_km double precision")
    op.execute(BACKFILL)
    op.execute(
        "CREATE INDEX sites_list_node_ix ON sites (dist_node_km) INCLUDE (estimated_mw, area_ha, powiat)"
        " WHERE kind = 'standard' AND NOT excluded"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS sites_list_node_ix")
    op.execute("ALTER TABLE sites DROP COLUMN IF EXISTS dist_node_km")
