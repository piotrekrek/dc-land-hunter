"""Sites joined across powiat borders (owner's decision 30.12.2026).

`border_pieces` keeps the parcel clusters of each searched powiat that reach its border, also those too small to
be a site, so the search of a neighbour can join them with its own. `sites.joined_powiats` marks a joined site;
`sites.joined_into` marks a stored site that is part of one and is therefore left out of the lists.

Revision ID: 0034
Revises: 0033
Create Date: 2026-12-31
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0034"
down_revision: str | None = "0033"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE sites ADD COLUMN joined_powiats text[], ADD COLUMN joined_into text;
        CREATE INDEX ix_sites_joined_powiats ON sites USING gin (joined_powiats)
            WHERE joined_powiats IS NOT NULL;
        CREATE INDEX ix_sites_joined_into ON sites (joined_into) WHERE joined_into IS NOT NULL;
        CREATE TABLE border_pieces (
            piece_id text NOT NULL,
            powiat text NOT NULL,
            parcel_ids text[] NOT NULL,
            geom geometry(Geometry, 2180) NOT NULL,
            PRIMARY KEY (powiat, piece_id)
        );
        CREATE INDEX ix_border_pieces_geom ON border_pieces USING gist (geom);
        """
    )


def downgrade() -> None:
    # Joined sites go; their parts are kept, still marked excluded until the next search of their powiat.
    op.execute(
        """
        DELETE FROM sites WHERE joined_powiats IS NOT NULL;
        DROP TABLE border_pieces;
        ALTER TABLE sites DROP COLUMN joined_into, DROP COLUMN joined_powiats;
        """
    )
