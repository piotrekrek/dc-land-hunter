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

from dclh_pipeline.config import Pse100, load_scoring
from dclh_pipeline.db import session_scope
from dclh_pipeline.profiles import StationDistances

PAGE = 2000  # sites per batch and transaction


class StationRow(NamedTuple):
    node_osm_id: int | None
    node_km: float | None
    node2_osm_id: int | None
    node2_km: float | None


# The nearest station of a geometry and the nearest one that is independent of it, as one row: (id, km, second
# id, second km). Exact distance to the site outline, not the bounding-box `<->` order: there are only about
# 100 stations. The second station lies at least `:sep_m` metres from the first
# (`pse100.min_station_separation_km`):
# OSM can hold one physical substation as two points (Świebodzice, 329 m), which are not independent. The row
# is NULL where there is none.
def _nearest(geom: str) -> str:
    return f"""
    (WITH r AS (SELECT n.osm_id, n.geom AS g, ST_Distance({geom}, n.geom) / 1000.0 AS km,
                       row_number() OVER (ORDER BY ST_Distance({geom}, n.geom), n.osm_id) AS rk
                FROM substations n
                WHERE n.cls = 'NODE_220_400' AND n.station_class = 'operator_gpz')
     SELECT f.osm_id, f.km, s2.osm_id, s2.km
     FROM r f LEFT JOIN LATERAL (SELECT r2.osm_id, r2.km FROM r r2
                                 WHERE r2.rk > 1 AND ST_Distance(r2.g, f.g) >= :sep_m
                                 ORDER BY r2.rk LIMIT 1) s2 ON true
     WHERE f.rk = 1)"""


_LINK_BATCH = text(
    f"""
    UPDATE sites s SET (node_osm_id, node_km, node2_osm_id, node2_km) = {_nearest("s.geom")}
    WHERE s.site_id IN (SELECT site_id FROM sites WHERE kind = 'standard' AND (node_km IS NULL OR :redo)
                        AND site_id > :last ORDER BY site_id LIMIT :n)
    RETURNING s.site_id, s.node_osm_id
    """
)

# The same rows for outlines that are not stored yet (a search writes sites and their verdicts in one go).
_FOR_GEOMETRIES = text(
    f"""
    SELECT g.ord, n.id1, n.km1, n.id2, n.km2
    FROM unnest(CAST(:wkbs AS bytea[])) WITH ORDINALITY AS g(w, ord)
         LEFT JOIN LATERAL (SELECT * FROM {_nearest("ST_SetSRID(ST_GeomFromWKB(g.w), 2180)")}
                  AS t(id1, km1, id2, km2)) n ON true
    ORDER BY g.ord
    """
)


def _sep_m() -> float:
    return load_scoring().pse100.min_station_separation_km * 1000.0


def for_geometries(session: Session, wkbs: Sequence[bytes]) -> list[StationRow]:
    """The nearest station and the nearest independent one of each outline (EPSG:2180 WKB), in order."""
    if not wkbs:
        return []
    rows = session.execute(_FOR_GEOMETRIES, {"wkbs": list(wkbs), "sep_m": _sep_m()}).all()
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


def backfill_node_ids(*, dry_run: bool = False, limit: int | None = None, redo: bool = False) -> LinkStats:
    """Fill the stations on standard sites that have none, page by page (a dry run only counts them).

    `redo`: recompute every standard site, e.g. after `min_station_separation_km` changed.

    Sites with no station in the table stay NULL, so a rerun sees them again (cheap, writes nothing new).
    `limit` stops after about that many sites.
    """
    stats, last = LinkStats(), ""
    while limit is None or stats.sites < limit:
        with session_scope() as session:
            if dry_run:
                ids = session.scalars(
                    text(
                        "SELECT site_id FROM sites WHERE kind = 'standard' AND (node_km IS NULL OR :redo) "
                        "AND site_id > :last ORDER BY site_id LIMIT :n"
                    ),
                    {"last": last, "n": PAGE, "redo": redo},
                ).all()
                stats.sites += len(ids)
                if len(ids) < PAGE:
                    break
                last = ids[-1]
                continue
            rows = session.execute(
                _LINK_BATCH, {"last": last, "n": PAGE, "redo": redo, "sep_m": _sep_m()}
            ).all()
            if not rows:
                break
            last = max(r[0] for r in rows)
            stats.sites += len(rows)
            stats.linked += sum(1 for r in rows if r[1] is not None)
        if len(rows) < PAGE:
            break
    return stats
