"""OSM description of a power line for the map popup: `name`, `ref`, `cables` (PLAN.md R5 = D7).

`circuits`, `operator` and `dso` already existed but the loader never filled them (production, 19.12.2026:
16,105 lines, 0 with circuits, operator or dso). The next `dclh load-grid` fills all of them from the OSM tags.
`tiles.lines` is recreated to serve the new columns; nullable columns without a default are added instantly.

Revision ID: 0027
Revises: 0026
Create Date: 2026-12-19
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0027"
down_revision: str | None = "0026"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_VIEW = """
    CREATE VIEW tiles.lines AS
        SELECT osm_id, voltage, circuits, operator, dso, confidence, {extra}
               geom::geometry(LineString, 2180) AS geom
        FROM lines
        WHERE voltage >= 110000
"""


def upgrade() -> None:
    op.execute("DROP VIEW IF EXISTS tiles.lines")
    op.execute("ALTER TABLE lines ADD COLUMN name text, ADD COLUMN ref text, ADD COLUMN cables integer")
    op.execute(_VIEW.format(extra="name, ref, cables,"))


def downgrade() -> None:
    op.execute("DROP VIEW IF EXISTS tiles.lines")
    op.execute(
        "ALTER TABLE lines DROP COLUMN IF EXISTS name, DROP COLUMN IF EXISTS ref, DROP COLUMN IF EXISTS cables"
    )
    op.execute(_VIEW.format(extra=""))
