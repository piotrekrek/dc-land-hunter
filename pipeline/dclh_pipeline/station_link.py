"""The two nearest PSE 220/400 kV stations of each site (`node_osm_id`, `node_km`, `node2_*`; 0024, 0026).

A station is a `substations` row with `cls = 'NODE_220_400'` and `station_class = 'operator_gpz'`
(customer and generator switchyards are not PSE stations); the nearest two, at any distance. A search
writes them with the sites (`for_geometries`); `backfill_node_ids` fills the stored ones in batches, without
a rescore. Both use the same SQL, so they cannot disagree.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import NamedTuple

from sqlalchemy import text
from sqlalchemy.orm import Session

from dclh_pipeline.config import Pse100
from dclh_pipeline.db import session_scope
from dclh_pipeline.profiles import StationDistances

PAGE = 2000  # sites per batch and transaction


class StationRow(NamedTuple):
    node_osm_id: int | None
    node_km: float | None
    node2_osm_id: int | None
    node2_km: float | None


# The two nearest stations of a geometry, as one row: (id, km, second id, second km). Exact distance to the
# site outline, not the bounding-box `<->` order: there are only about 100 stations. Both are distinct rows
# (the second PSE station of the PSE 100+ rule, migration 0026). The row is all NULL when there is none.
def _nearest(geom: str) -> str:
    return f"""
    (SELECT max(x.osm_id) FILTER (WHERE x.rk = 1), max(x.km) FILTER (WHERE x.rk = 1),
            max(x.osm_id) FILTER (WHERE x.rk = 2), max(x.km) FILTER (WHERE x.rk = 2)
     FROM (SELECT n.osm_id, ST_Distance({geom}, n.geom) / 1000.0 AS km,
                  row_number() OVER (ORDER BY ST_Distance({geom}, n.geom), n.osm_id) AS rk
           FROM substations n
           WHERE n.cls = 'NODE_220_400' AND n.station_class = 'operator_gpz') x
     WHERE x.rk <= 2)"""


_LINK_BATCH = text(
    f"""
    UPDATE sites s SET (node_osm_id, node_km, node2_osm_id, node2_km) = {_nearest("s.geom")}
    WHERE s.site_id IN (SELECT site_id FROM sites WHERE kind = 'standard' AND node_km IS NULL
                        AND site_id > :last ORDER BY site_id LIMIT :n)
    RETURNING s.site_id, s.node_osm_id
    """
)

# The same rows for outlines that are not stored yet (a search writes sites and their verdicts in one go).
_FOR_GEOMETRIES = text(
    f"""
    SELECT g.ord, n.id1, n.km1, n.id2, n.km2
    FROM unnest(CAST(:wkbs AS bytea[])) WITH ORDINALITY AS g(w, ord),
         LATERAL (SELECT * FROM {_nearest("ST_SetSRID(ST_GeomFromWKB(g.w), 2180)")}
                  AS t(id1, km1, id2, km2)) n
    ORDER BY g.ord
    """
)


def for_geometries(session: Session, wkbs: Sequence[bytes]) -> list[StationRow]:
    """The two nearest stations of each outline (EPSG:2180 WKB), in the order given."""
    if not wkbs:
        return []
    rows = session.execute(_FOR_GEOMETRIES, {"wkbs": list(wkbs)}).all()
    return [StationRow(r[1], r[2], r[3], r[4]) for r in rows]


def distances(row: StationRow, rules: Pse100) -> StationDistances:
    """The PSE 100+ profile's input from stored columns; `linked` is False until the distances are stored."""
    return StationDistances(
        rules.max_km, row.node_km is not None, row.node_km, row.node2_km, rules.min_stations
    )


@dataclass
class LinkStats:
    sites: int = 0
    linked: int = 0  # sites that got a station (zero when the substations table has no such station)


def backfill_node_ids(*, dry_run: bool = False, limit: int | None = None) -> LinkStats:
    """Fill `node_osm_id` on standard sites that have none, page by page (a dry run only counts them).

    Sites with no station in the table stay NULL, so a rerun sees them again (cheap, writes nothing new).
    `limit` stops after about that many sites.
    """
    stats, last = LinkStats(), ""
    while limit is None or stats.sites < limit:
        with session_scope() as session:
            if dry_run:
                ids = session.scalars(
                    text(
                        "SELECT site_id FROM sites WHERE kind = 'standard' AND node_km IS NULL "
                        "AND site_id > :last ORDER BY site_id LIMIT :n"
                    ),
                    {"last": last, "n": PAGE},
                ).all()
                stats.sites += len(ids)
                if len(ids) < PAGE:
                    break
                last = ids[-1]
                continue
            rows = session.execute(_LINK_BATCH, {"last": last, "n": PAGE}).all()
            if not rows:
                break
            last = max(r[0] for r in rows)
            stats.sites += len(rows)
            stats.linked += sum(1 for r in rows if r[1] is not None)
        if len(rows) < PAGE:
            break
    return stats
