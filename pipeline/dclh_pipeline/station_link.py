"""Which PSE 220/400 kV station is nearest to each site (`sites.node_osm_id`, migration 0024; PLAN.md E1).

The station is the nearest `substations` row with `cls = 'NODE_220_400'` and `station_class = 'operator_gpz'`
(customer and generator switchyards are not PSE stations), at any distance. A search links the sites it has
just written; `backfill_node_ids` fills the stored ones in batches, without a rescore. Both use the same SQL,
so they cannot disagree.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.orm import Session

from dclh_pipeline.db import session_scope

PAGE = 2000  # sites per batch and transaction

# Exact distance to the site outline, not the bounding-box `<->` order: there are only about 100 stations.
_NEAREST = """
    (SELECT n.osm_id FROM substations n
     WHERE n.cls = 'NODE_220_400' AND n.station_class = 'operator_gpz'
     ORDER BY ST_Distance(s.geom, n.geom), n.osm_id LIMIT 1)
"""

_LINK_POWIAT = text(
    f"UPDATE sites s SET node_osm_id = {_NEAREST} WHERE s.powiat = :powiat AND s.kind = 'standard'"
)

_LINK_BATCH = text(
    f"""
    UPDATE sites s SET node_osm_id = {_NEAREST}
    WHERE s.site_id IN (SELECT site_id FROM sites WHERE kind = 'standard' AND node_osm_id IS NULL
                        AND site_id > :last ORDER BY site_id LIMIT :n)
    RETURNING s.site_id, s.node_osm_id
    """
)


def link_powiat(session: Session, powiat: str) -> None:
    """Set the nearest station on the standard sites of one powiat (inside the caller's transaction)."""
    session.execute(_LINK_POWIAT, {"powiat": powiat})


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
                        "SELECT site_id FROM sites WHERE kind = 'standard' AND node_osm_id IS NULL "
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
