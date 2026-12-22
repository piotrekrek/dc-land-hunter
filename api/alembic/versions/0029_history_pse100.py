"""`site_history` keeps the PSE 100+ verdict too; the unused tables `buildings` and `settings` go.

Rows written before this migration have no PSE 100+ verdict (NULL), so `what_changed` compares it only between rows
that have one. `buildings` and `settings` (migrations 0001 and 0002) were never read or written by any code. Each is
dropped only when it is empty, so nothing stored by hand is lost.

Revision ID: 0029
Revises: 0028
Create Date: 2026-12-22
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0029"
down_revision: str | None = "0028"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE site_history ADD COLUMN verdict_pse100 text, ADD COLUMN prev_verdict_pse100 text;
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM buildings) THEN DROP TABLE buildings; END IF;
            IF NOT EXISTS (SELECT 1 FROM settings) THEN DROP TABLE settings; END IF;
        END $$;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS buildings (
            id          bigserial PRIMARY KEY,
            ext_id      text NOT NULL,
            source_id   text NOT NULL,
            residential boolean NOT NULL DEFAULT false,
            as_of       timestamptz,
            geom        geometry(Polygon, 2180) NOT NULL,
            UNIQUE (source_id, ext_id)
        );
        CREATE INDEX IF NOT EXISTS buildings_geom_gix ON buildings USING gist (geom);
        CREATE TABLE IF NOT EXISTS settings (
            key         text PRIMARY KEY,
            value       jsonb NOT NULL,
            updated_at  timestamptz NOT NULL DEFAULT now()
        );
        ALTER TABLE site_history DROP COLUMN verdict_pse100, DROP COLUMN prev_verdict_pse100;
        """
    )
