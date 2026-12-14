"""Per-account "failures seen" time for the nav badge on Zadania.

A nullable column without a default is added instantly and loses nothing: NULL means "never opened the page",
so the badge shows every current failure, as before. Downgrade drops only this column.

Revision ID: 0023
Revises: 0022
Create Date: 2026-12-14
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0023"
down_revision: str | None = "0022"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TABLE users ADD COLUMN jobs_seen_at timestamptz")


def downgrade() -> None:
    op.execute("ALTER TABLE users DROP COLUMN IF EXISTS jobs_seen_at")
