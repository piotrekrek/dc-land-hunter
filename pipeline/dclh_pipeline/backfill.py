"""Fill facts on stored sites from their geometry, without a new search: the one loop the backfills share.

A search computes every fact, but the nightly run reaches each powiat only every few weeks. `merge_facts`
walks the stored sites in pages and merges what `patch` returns into `detail.features`; the score, profiles
and `site_history` are left alone. Facts the score or the verdicts read (own 110 kV station, buildings) need
`dclh rescore-all` afterwards.

A site for which `patch` returns {} is not written, so a rerun on the same data writes nothing. `limit` stops
after about that many written sites, so a large rewrite can run in batches with a `VACUUM` between them (each
written row leaves a dead copy of its `detail` until then).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from shapely import wkb
from shapely.geometry.base import BaseGeometry
from sqlalchemy import text

from dclh_pipeline.db import session_scope
from dclh_pipeline.scoring.rating import to_jsonable
from dclh_pipeline.scoring.types import Fact, SiteFeatures

PAGE = 2000  # sites per page and transaction

_MERGE = text(
    """
    UPDATE sites SET
        detail = jsonb_set(detail, '{features}', COALESCE(detail -> 'features', '{}'::jsonb)
                                                 || CAST(:facts AS jsonb))
    WHERE site_id = :site_id
    """
)

Patch = Callable[[dict[str, Any], BaseGeometry], dict[str, Any]]


@dataclass
class BackfillStats:
    sites: int = 0
    written: int = 0
    missing: int = 0  # sites for which the fact came out missing (stored as JSON null)


def fact_json(fact: Fact[Any] | None) -> Any:
    """The stored JSON form of a fact (None stays null, like a search stores it)."""
    return to_jsonable(fact)


def changed(stored: dict[str, Any], facts: dict[str, Any]) -> dict[str, Any]:
    """`facts` (stored JSON form) when any of them differs from the stored one, else {} (nothing to write)."""
    return {} if all(stored.get(k) == v for k, v in facts.items()) else facts


def merge_facts(
    patch: Patch, *, dry_run: bool, limit: int | None = None, powiat: str | None = None
) -> BackfillStats:
    """Merge `patch(stored features, geometry)` into the features of every stored site (or of one powiat: the
    first four digits of the first parcel id). `dry_run`: count, write nothing."""
    where = "AND left(parcel_ids[1], 4) = :powiat " if powiat is not None else ""
    params: dict[str, Any] = {"n": PAGE} | ({"powiat": powiat} if powiat is not None else {})
    stats, last = BackfillStats(), ""
    while True:
        with session_scope() as session:
            rows = session.execute(
                text(
                    "SELECT site_id, detail -> 'features', ST_AsBinary(geom) FROM sites "
                    f"WHERE site_id > :last AND geom IS NOT NULL {where}ORDER BY site_id LIMIT :n"
                ),
                params | {"last": last},
            ).all()
            updates = []
            for site_id, features, geom in rows:
                facts = patch(features or {}, wkb.loads(bytes(geom)))
                if facts:
                    updates.append({"site_id": site_id, "facts": json.dumps(facts, ensure_ascii=False)})
            stats.sites += len(rows)
            stats.written += len(updates)
            if updates and not dry_run:
                session.execute(_MERGE, updates)
        if not rows or (limit is not None and stats.written >= limit):
            break
        last = rows[-1][0]
    return stats


def backfill_fact(
    key: str,
    compute: Callable[[BaseGeometry], Fact[Any] | None],
    *,
    dry_run: bool = False,
    limit: int | None = None,
) -> BackfillStats:
    """Store `compute(geometry)` as `detail.features[key]` on every site whose stored one differs."""
    if key not in SiteFeatures.__dataclass_fields__:
        raise ValueError(f"unknown feature {key!r}")
    missing = 0

    def patch(stored: dict[str, Any], geom: BaseGeometry) -> dict[str, Any]:
        nonlocal missing
        new = fact_json(compute(geom))
        missing += new is None
        return changed(stored, {key: new})

    stats = merge_facts(patch, dry_run=dry_run, limit=limit)
    stats.missing = missing
    return stats
