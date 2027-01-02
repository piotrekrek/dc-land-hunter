"""Keep the plan ogólny fact of the gmina current: refetch the register's act list, then redo the verdicts."""

from __future__ import annotations

import json
from collections import Counter
from typing import Any

from shapely import wkb
from sqlalchemy import text

from dclh_pipeline import built_up
from dclh_pipeline.config import load_sources
from dclh_pipeline.db import session_scope
from dclh_pipeline.http import PoliteClient
from dclh_pipeline.profiles import features_from_detail
from dclh_pipeline.scoring.rating import UPDATE_VERDICTS, RatingRules, verdict_columns
from dclh_pipeline.settings import get_settings
from dclh_pipeline.snapshots import SnapshotStore
from dclh_pipeline.sources.ru import RuActRegisterConnector

REPROFILE_PAGE = 2000  # sites per page

# (profile, stored verdict, new verdict) -> active standard sites, the ones the lists and reports count
Moves = Counter[tuple[str, str, str]]


def reprofile_sites(*, dry_run: bool = False, moves: Moves | None = None) -> int:
    """Recompute the profile verdicts of every stored site from its stored features (no new search).

    The gmina's plan ogólny status comes from the latest act list. It goes into the verdict only: the stored
    features keep what the search saw. Returns the number of sites.
    `dry_run` writes nothing; `moves` is filled with how the verdicts change.
    """
    rating = RatingRules.load()
    done, last = 0, ""
    # In pages by site_id: all 100k+ sites' features at once do not fit in a worker's memory.
    while True:
        with session_scope() as session:
            rows = session.execute(
                text(
                    "SELECT site_id, detail -> 'features' AS features, parcel_ids[1] AS parcel_id, kind, "
                    "ST_AsBinary(ST_Centroid(geom)) AS centroid, node_km, node2_km, profiles, excluded, "
                    "detail -> 'score' AS score "
                    "FROM sites WHERE site_id > :last "
                    "ORDER BY site_id LIMIT :n"
                ),
                {"last": last, "n": REPROFILE_PAGE},
            ).all()
            updates = []
            for r in rows:
                verdicts = rating.verdicts(
                    features_from_detail(r.features),
                    (r.score or {}).get("exclusions", []),
                    rating.of(r.kind, r.centroid and wkb.loads(bytes(r.centroid))),
                    parcel_id=r.parcel_id,
                    node_km=r.node_km,
                    node2_km=r.node2_km,
                )
                new = built_up.hold_columns(verdict_columns(verdicts), built_up.held_at(r.score))
                rated = json.loads(new["profiles"])
                if moves is not None and r.kind == "standard" and not r.excluded:
                    for profile, verdict in rated.items():
                        before = ((r.profiles or {}).get(profile) or {}).get("category", "none")
                        moves[profile, before, verdict["category"]] += 1
                if r.profiles != rated:  # an unchanged row is not rewritten
                    updates.append({"site_id": r.site_id} | new)
            if updates and not dry_run:
                session.execute(UPDATE_VERDICTS, updates)
        if not rows:
            break
        done, last = done + len(rows), rows[-1].site_id
    return done


def refresh_plan_register() -> dict[str, Any]:
    """Fetch the act list again (about 10 minutes), keep it as the fallback once it parses, redo the verdicts.

    A failed or incomplete fetch raises before anything is written, so the verdicts keep the last good list.
    A tile that stays silent does not fail it: the connector keeps the last list's acts next to the fresh
    ones (nothing is dropped), and the summary names the silent tiles. A list short against the nationwide
    count is filled in the same way (`missing_acts`). Too many silent tiles raise.
    """
    settings = get_settings()
    config = load_sources()
    spec = config.get("ru_acts")
    store = SnapshotStore(settings.raw_dir)
    connector = RuActRegisterConnector(spec)
    with PoliteClient(
        user_agent=settings.user_agent,
        rate_limit_per_s=config.defaults.rate_limit_per_s,
        timeout_s=config.defaults.timeout_s,
        retries=2,
    ) as client:
        snapshot = connector.fetch(client, store)
    acts = connector.parse(snapshot)
    store.mark_good(snapshot)
    return {
        "acts": len(acts),
        "silent_tiles": [list(t) for t in connector.silent_tiles],
        "missing_acts": connector.missing_acts,
        "sites": reprofile_sites(),
    }
