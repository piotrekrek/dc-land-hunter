"""PSE station information: wind/PV capacity nearby and the owner's hand notes (PLAN.md R4).

`station_res` is filled by `dclh backfill-station-res` from the OSM RES layer (estimated, informational).
`station_notes` is filled by `dclh import-manual pse_station_notes <file>` (owner's table, replaced as a whole).
Neither table has a foreign key to `substations`: `dclh load-grid` replaces that table. The map view
`tiles.substations` gains the figures and the note, appended after `geom` (the only change `CREATE OR REPLACE
VIEW` allows).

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


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE station_res (
            station_id    bigint PRIMARY KEY,
            wind_mw       double precision NOT NULL,
            solar_mw      double precision NOT NULL,
            wind_objects  integer NOT NULL,
            solar_objects integer NOT NULL,
            radius_km     double precision NOT NULL,
            source_id     text NOT NULL DEFAULT 'osm_power',
            as_of         timestamptz,
            confidence    text NOT NULL DEFAULT 'estimated'
        );
        CREATE TABLE station_notes (
            station_id      bigint PRIMARY KEY,
            name            text,
            modernised_year integer,
            sections        text,
            note            text,
            noted_on        date,
            source          text
        );
        CREATE OR REPLACE VIEW tiles.substations AS
            SELECT s.osm_id, s.name, s.operator, s.dso, s.cls, s.confidence, s.voltages, s.foreign_operator,
                   s.geom::geometry(Point, 2180) AS geom,
                   r.wind_mw AS res_wind_mw, r.solar_mw AS res_solar_mw, r.radius_km AS res_km,
                   n.note AS station_note
            FROM substations s
            LEFT JOIN station_res r ON r.station_id = s.osm_id
            LEFT JOIN station_notes n ON n.station_id = s.osm_id;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP VIEW tiles.substations;
        CREATE VIEW tiles.substations AS
            SELECT osm_id, name, operator, dso, cls, confidence, voltages, foreign_operator,
                   geom::geometry(Point, 2180) AS geom
            FROM substations;
        DROP TABLE IF EXISTS station_notes, station_res;
        """
    )
