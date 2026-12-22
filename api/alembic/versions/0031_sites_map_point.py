"""The map point of every site (`sites.map_x`, `map_y`), so a tile of points is read from an index alone.

The tiles of "Mapa i lista" show a site as its centroid in Web Mercator. Computing it means reading every outline and
projecting it: for the 97k sites "do weryfikacji" a tile of the whole country took 3-8 s on production (December 2026).
With the point stored, `sites_map_ix` holds all that such a tile needs.

Why a trigger and not a stored generated column: adding one rewrites the whole table with its TOAST, more than the
VPS disk had free (see 0022). And not the search's INSERT: a worker still on the old code during a deploy would leave
the point empty, and the site would be missing from the map.

The backfill updates only the `standard` rows, the only ones the list and the map show; small plots get the point on
their powiat's next search. The index is read alone only after a VACUUM, so run one after the upgrade
(docs/RUNBOOK.md) or wait for autovacuum.

Revision ID: 0031
Revises: 0030
Create Date: 2026-12-22
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0031"
down_revision: str | None = "0030"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE sites ADD COLUMN map_x double precision, ADD COLUMN map_y double precision;

        CREATE FUNCTION public.sites_set_map_point() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE
            p geometry := ST_Transform(ST_Centroid(NEW.geom), 3857);
        BEGIN
            NEW.map_x := ST_X(p);
            NEW.map_y := ST_Y(p);
            RETURN NEW;
        END
        $$;

        CREATE TRIGGER sites_map_point BEFORE INSERT OR UPDATE OF geom ON sites
            FOR EACH ROW EXECUTE FUNCTION public.sites_set_map_point();

        UPDATE sites s SET map_x = ST_X(c.p), map_y = ST_Y(c.p)
        FROM (
            SELECT site_id, ST_Transform(ST_Centroid(geom), 3857) AS p FROM sites WHERE kind = 'standard'
        ) c
        WHERE c.site_id = s.site_id;

        -- Parallel workers can run out of shared memory in the db container (docs/RUNBOOK.md, 16.12.2026).
        SET LOCAL max_parallel_maintenance_workers = 0;
        CREATE INDEX sites_map_ix ON sites (map_x, map_y)
            INCLUDE (site_id, area_ha, estimated_mw, powiat, dist_node_km,
                     verdict_built, verdict_container, verdict_pse100)
            WHERE kind = 'standard' AND NOT excluded;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TRIGGER IF EXISTS sites_map_point ON sites;
        DROP FUNCTION IF EXISTS public.sites_set_map_point();
        ALTER TABLE sites DROP COLUMN IF EXISTS map_x, DROP COLUMN IF EXISTS map_y;
        """
    )  # drops the index too
