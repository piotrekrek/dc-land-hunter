"""Sites with a confirmed "Teren zabudowany" report leave the map (`sites.built_up_confirmed`).

The column copies the hold kept in `detail.score` (`dclh_pipeline/built_up.py`), so the tiles can filter on it
without reading the JSON. Downgrade drops the column: held sites stay excluded, and the map draws them grey.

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

# Edge of the Web Mercator world in metres (as in 0007).
WORLD_M = "40075016.6856"


def _tiles(where: str) -> None:
    """Migration 0014's site layers (sites, and their cluster bubbles), with an extra condition on the sites."""
    op.execute(
        f"""
        CREATE OR REPLACE VIEW tiles.sites AS
            SELECT s.site_id, s.powiat, s.score, s.excluded, s.area_ha, s.estimated_mw,
                   s.geom::geometry(Geometry, 2180) AS geom
            FROM sites s
            WHERE s.kind = 'standard'{where};

        CREATE OR REPLACE FUNCTION public.tile_site_cluster_cells(z integer, x integer, y integer)
        RETURNS TABLE (n bigint, best double precision, px double precision, py double precision)
        LANGUAGE sql STABLE PARALLEL SAFE AS $$
            WITH env AS (SELECT ST_TileEnvelope(z, x, y) AS g, {WORLD_M} / (2 ^ z) / 8 AS cell),
            pts AS (
                SELECT ST_X(p) AS px, ST_Y(p) AS py, s.score, s.excluded
                FROM sites s, env,
                     LATERAL (SELECT ST_Transform(ST_Centroid(s.geom), 3857) AS p) c
                WHERE (z < 5 OR s.geom && ST_Transform(env.g, 2180))
                  AND s.kind = 'standard'{where}
                  AND ST_X(p) >= ST_XMin(env.g) AND ST_X(p) < ST_XMax(env.g)
                  AND ST_Y(p) >= ST_YMin(env.g) AND ST_Y(p) < ST_YMax(env.g)
            )
            SELECT count(*)::bigint,
                   max(pts.score) FILTER (WHERE NOT pts.excluded),
                   avg(pts.px), avg(pts.py)
            FROM pts, env
            GROUP BY floor(pts.px / env.cell), floor(pts.py / env.cell)
        $$;
        """
    )


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE sites ADD COLUMN built_up_confirmed boolean NOT NULL DEFAULT false;
        CREATE INDEX sites_built_up_confirmed_ix ON sites (site_id) WHERE built_up_confirmed;
        """
    )
    _tiles(" AND NOT s.built_up_confirmed")


def downgrade() -> None:
    _tiles("")
    op.execute("ALTER TABLE sites DROP COLUMN IF EXISTS built_up_confirmed")  # drops its index too
