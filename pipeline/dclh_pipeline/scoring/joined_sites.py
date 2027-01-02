"""The stored side of sites joined across powiat borders: the pieces, and the parts a joined site replaces.

The parts of a joined site stay in `sites` (watches, notes and links keep working) but are excluded with the
reason on their card and `joined_into` naming the joined site. When the joined site goes, they come back.
Everything runs in the transaction of `write_sites`.
"""

from __future__ import annotations

import json
from collections.abc import Collection, Sequence
from datetime import datetime
from typing import Any

from shapely import wkb
from shapely.geometry.base import BaseGeometry
from sqlalchemy import text
from sqlalchemy.orm import Session

from dclh_pipeline.model.joining import Piece
from dclh_pipeline.model.sites import GAP_M
from dclh_pipeline.scoring import history
from dclh_pipeline.scoring.rating import JOINED_KEY

# A piece already used by a joined site that `:powiat` has no part in is taken. A free part of a
# built-up cluster has the minimum area, so its own site is always stored next to it, with the fact.
_FREE = """
    SELECT b.powiat, b.parcel_ids, ST_AsBinary(b.geom) AS wkb, EXISTS (
        SELECT 1 FROM sites s WHERE s.powiat = b.powiat AND s.joined_powiats IS NULL
          AND s.parcel_ids && b.parcel_ids
          AND s.detail #>> '{{features,cut_from_built_up,value}}' = 'true'
      ) AS free_part
    FROM border_pieces b
    WHERE b.powiat <> :powiat AND {where}
      AND NOT EXISTS (
        SELECT 1 FROM sites j WHERE j.joined_powiats IS NOT NULL AND NOT j.joined_powiats @> ARRAY[:powiat]
          AND j.joined_powiats @> ARRAY[b.powiat] AND j.parcel_ids && b.parcel_ids
      )
    ORDER BY b.powiat, b.piece_id
"""
_FREE_NEAR = text(
    _FREE.format(where="ST_DWithin(b.geom, ST_Boundary(ST_SetSRID(ST_GeomFromWKB(:area), 2180)), :m)")
)
_FREE_IN = text(_FREE.format(where="b.powiat = ANY(:powiats)"))
_INSERT_PIECE = text(
    "INSERT INTO border_pieces (piece_id, powiat, parcel_ids, geom) "
    "VALUES (:piece_id, :powiat, :parcel_ids, ST_SetSRID(ST_GeomFromWKB(:wkb), 2180))"
)


def free_pieces(session: Session, powiat: str, area: BaseGeometry) -> list[Piece]:
    """The neighbours' stored pieces along the border of `area` that its search may join."""
    rows = session.execute(_FREE_NEAR, {"powiat": powiat, "area": wkb.dumps(area), "m": 2 * GAP_M})
    return [Piece(r.powiat, tuple(r.parcel_ids), wkb.loads(bytes(r.wkb)), r.free_part) for r in rows]


def still_free(session: Session, powiat: str, powiats: Collection[str]) -> set[str]:
    """The parcels of `powiats` that are still in a free piece: another search may have run meanwhile."""
    if not powiats:
        return set()
    rows = session.execute(_FREE_IN, {"powiat": powiat, "powiats": sorted(powiats)})
    return {pid for r in rows for pid in r.parcel_ids}


def store_pieces(session: Session, powiat: str, pieces: Sequence[Piece]) -> None:
    session.execute(text("DELETE FROM border_pieces WHERE powiat = :powiat"), {"powiat": powiat})
    if pieces:
        session.execute(
            _INSERT_PIECE,
            [
                {
                    "piece_id": min(p.parcel_ids),
                    "powiat": powiat,
                    "parcel_ids": list(p.parcel_ids),
                    "wkb": wkb.dumps(p.geom),
                }
                for p in pieces
            ],
        )


def part_exclusion(area_ha: float) -> dict[str, Any]:
    ha = f"{area_ha:.1f}".replace(".", ",")
    return {
        "key": JOINED_KEY,
        "mode": "exclude",
        "reason_pl": f"część większego terenu ({ha} ha) po obu stronach granicy powiatów",
        "penalty_points": 0.0,
    }


def hide_part(row: dict[str, Any], joined: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """A row about to be written, excluded when some of its land is in one of the `joined` rows."""
    into = next((j for j in joined if not set(j["parcel_ids"]).isdisjoint(row["parcel_ids"])), None)
    if into is None:
        return row
    detail = json.loads(row["detail"])
    score = detail["score"]
    score |= {"excluded": True, "exclusions": [*score["exclusions"], part_exclusion(into["area_ha"])]}
    return row | {
        "excluded": True,
        "joined_into": into["site_id"],
        "detail": json.dumps(detail, ensure_ascii=False),
    }


def partners(session: Session, powiat: str) -> set[str]:
    """The other powiats that share a stored joined site with this one."""
    rows = session.execute(
        text("SELECT DISTINCT unnest(joined_powiats) FROM sites WHERE joined_powiats @> ARRAY[:powiat]"),
        {"powiat": powiat},
    )
    return {str(t) for t in rows.scalars()} - {powiat}


_RELEASE = text(
    """
    UPDATE sites SET joined_into = NULL,
        excluded = EXISTS (SELECT 1 FROM jsonb_array_elements(e.rest) x WHERE x ->> 'mode' = 'exclude'),
        detail = jsonb_set(jsonb_set(detail, '{score,exclusions}', e.rest), '{score,excluded}',
            to_jsonb(EXISTS (SELECT 1 FROM jsonb_array_elements(e.rest) x WHERE x ->> 'mode' = 'exclude')))
    FROM (
        SELECT s.site_id AS id, (
            SELECT COALESCE(jsonb_agg(x), '[]'::jsonb)
            FROM jsonb_array_elements(s.detail #> '{score,exclusions}') x WHERE x ->> 'key' <> :key
        ) AS rest
        FROM sites s
        WHERE s.joined_into IS NOT NULL AND s.powiat = ANY(:powiats)
          AND NOT EXISTS (
            SELECT 1 FROM sites j WHERE j.site_id = s.joined_into AND j.joined_powiats IS NOT NULL
          )
    ) e
    WHERE site_id = e.id
    RETURNING site_id
    """
)
_PARTS = text(
    """
    SELECT s.site_id, s.powiat, s.excluded, s.kind FROM sites s
    WHERE s.powiat = ANY(:powiats) AND s.joined_powiats IS NULL AND s.joined_into IS NULL
      AND s.parcel_ids && :parcels
    """
)
_HIDE = text(
    """
    UPDATE sites SET joined_into = :joined, excluded = true,
        detail = jsonb_set(jsonb_set(detail, '{score,exclusions}',
            (detail #> '{score,exclusions}') || jsonb_build_array(CAST(:reason AS jsonb))),
            '{score,excluded}', 'true')
    WHERE site_id = ANY(:ids)
    """
)


def sync_parts(
    session: Session, powiats: Collection[str], joined: Sequence[dict[str, Any]], at: datetime
) -> None:
    """Bring the parts stored under `powiats` in line with the joined sites, and note it in the history.

    `powiats`: the neighbours, not the searched powiat, whose rows are written with their parts already hidden
    (`hide_part`). `joined`: the rows of the joined sites just written. The parts of a joined site that is
    gone are released first; one that a new joined site takes is then hidden again, without a history row.
    """
    if not powiats:
        return
    before = history.kept_ids(session, powiats)
    session.execute(_RELEASE, {"powiats": sorted(powiats), "key": JOINED_KEY})
    for row in joined:
        parts = session.execute(_PARTS, {"powiats": sorted(powiats), "parcels": row["parcel_ids"]})
        if ids := [r.site_id for r in parts]:
            reason = json.dumps(part_exclusion(row["area_ha"]), ensure_ascii=False)
            session.execute(_HIDE, {"joined": row["site_id"], "ids": ids, "reason": reason})
    history.record_visibility(session, before, powiats, scored_at=at)
