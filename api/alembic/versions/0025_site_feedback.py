"""Site feedback ("Zgłoś błąd" on the site card).

No foreign key to `sites`: the nightly search rewrites that table by powiat and `site_id` hashes the parcel
set, so the report keeps a JSONB snapshot of the site as the reporter saw it. The comment is personal-data
adjacent (brief 9.6): reports are hard-deleted, never archived. Downgrade drops the table (reports typed since
the upgrade are lost).

Revision ID: 0025
Revises: 0024
Create Date: 2026-12-18
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0025"
down_revision: str | None = "0024"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE site_feedback (
            id          bigserial PRIMARY KEY,
            site_id     text NOT NULL,
            reason      text NOT NULL CHECK (reason IN ('built_up','land_use','zoning','grid','parcels',
                                                         'restriction','unavailable','other')),
            comment     text CHECK (comment IS NULL OR char_length(comment) <= 1000),
            snapshot    jsonb NOT NULL,
            status      text NOT NULL DEFAULT 'new' CHECK (status IN ('new','confirmed','rejected','fixed')),
            created_at  timestamptz NOT NULL DEFAULT now(),
            created_by  integer REFERENCES users (id) ON DELETE SET NULL,
            resolved_at timestamptz,
            resolved_by integer REFERENCES users (id) ON DELETE SET NULL,
            CHECK (reason <> 'other' OR comment IS NOT NULL)
        )
        """
    )
    op.execute("CREATE INDEX site_feedback_site_ix ON site_feedback (site_id)")
    op.execute("CREATE INDEX site_feedback_status_ix ON site_feedback (status, created_at DESC)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS site_feedback")
