"""Fill `built_up_pct` and `built_free_ha` on stored sites from the stored BDOT10k zips (no new search).

The facts arrived on 17.12.2026 (two "Warto" sites stood in the Bielany Wrocławskie logistics park). A search
fetches each powiat's BDOT10k zip and keeps it in the snapshot store, so the buildings of each powiat searched
so far are stored (in the local cache, or in R2 once evicted, which is most of them since 18.12.2026): this
reads the latest good zip per powiat, downloading it when needed, and merges the two facts into
`detail.features` of that powiat's sites (the powiat is the first four digits of the site's first parcel id).
A powiat without a stored zip is left out and reported; its next search fills the facts.

The facts score no points, so scores and `site_history` stay as they are. The verdicts read them: run
`dclh reprofile` afterwards. A site whose stored facts already match is skipped, so a rerun writes nothing.
Rewriting `detail` copies its TOASTed JSON: batch a large run (`limit`) and vacuum `sites` between batches.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field, replace
from typing import Any

from shapely import wkb
from shapely.geometry.base import BaseGeometry
from sqlalchemy import text

from dclh_pipeline.config import load_sources
from dclh_pipeline.db import session_scope
from dclh_pipeline.model.features import GeomIndex, Layer, built_up_facts
from dclh_pipeline.model.provenance import Confidence
from dclh_pipeline.scoring.rating import to_jsonable
from dclh_pipeline.settings import get_settings
from dclh_pipeline.snapshots import Snapshot, SnapshotStore, ensure_local
from dclh_pipeline.sources.bdot10k import Bdot10kConnector

PAGE = 2000
_POWIAT_ZIP = re.compile(r"/(\d{4})_GML\.zip$")

log = logging.getLogger(__name__)

_MERGE = text(
    """
    UPDATE sites SET
        detail = jsonb_set(detail, '{features}', COALESCE(detail -> 'features', '{}'::jsonb)
                                                 || CAST(:facts AS jsonb))
    WHERE site_id = :site_id
    """
)


def powiat_snapshots(store: SnapshotStore) -> dict[str, Snapshot]:
    """The latest good BDOT10k zip of each powiat in the manifest, by powiat TERYT (from the download URL).

    The zip may be evicted from the local cache to R2: `_local_zip` fetches it when its powiat comes up.
    """
    out: dict[str, Snapshot] = {}
    for snapshot in store.history("bdot10k"):  # oldest first: a later zip replaces an earlier one
        match = _POWIAT_ZIP.search(snapshot.url or "")
        if snapshot.good and match:
            out[match.group(1)] = snapshot
    return out


def _local_zip(snapshot: Snapshot | None) -> Snapshot | None:
    """The snapshot with its zip on disk (downloaded from R2 when evicted), or None when it is nowhere."""
    if snapshot is None:
        return None
    local = replace(snapshot, path=ensure_local(snapshot.path))
    return local if local.path.exists() else None


def buildings_patch(
    stored_features: dict[str, Any] | None, geom: BaseGeometry, layer: Layer
) -> dict[str, Any]:
    """The building facts of one site as stored JSON, or {} when the stored ones are already these."""
    facts = to_jsonable(built_up_facts(geom, layer))
    stored = stored_features or {}
    return {} if all(stored.get(k) == v for k, v in facts.items()) else facts


@dataclass
class BackfillStats:
    powiats: int = 0  # powiats whose zip was read
    seen: int = 0
    written: int = 0
    missing: list[str] = field(default_factory=list)  # powiats with stored sites but no stored zip


def backfill_buildings(*, dry_run: bool, limit: int | None = None) -> BackfillStats:
    """Merge the building facts into every stored site of a powiat with a zip (on disk or in R2).

    `dry_run`: count, write nothing. `limit`: stop after the powiat in which about this many sites were
    written, so the run can go in batches with a vacuum between them (a rerun skips written sites).
    """
    store = SnapshotStore(get_settings().raw_dir)
    zips = powiat_snapshots(store)
    connector_spec = load_sources().get("bdot10k")
    stats = BackfillStats()
    with session_scope() as session:
        powiats = [
            str(t)
            for (t,) in session.execute(
                text("SELECT DISTINCT left(parcel_ids[1], 4) FROM sites ORDER BY 1")
            ).all()
            if t
        ]
    for teryt in powiats:
        snapshot = _local_zip(zips.get(teryt))
        if snapshot is None:
            stats.missing.append(teryt)
            continue
        table = Bdot10kConnector(connector_spec, teryt=teryt).parse_all_buildings(snapshot)
        layer = Layer(
            source_id="bdot10k",
            index=GeomIndex(table.geometry),
            as_of=snapshot.fetched_at,
            confidence=Confidence.VERIFIED,
        )
        stats.powiats += 1
        stats.written += _backfill_powiat(teryt, layer, stats, dry_run=dry_run)
        log.info("BDOT10k buildings: powiat %s done (%d sites written so far)", teryt, stats.written)
        if limit is not None and stats.written >= limit:
            break
    return stats


def _backfill_powiat(teryt: str, layer: Layer, stats: BackfillStats, *, dry_run: bool) -> int:
    written, last = 0, ""
    while True:
        with session_scope() as session:
            rows = session.execute(
                text(
                    "SELECT site_id, detail -> 'features', ST_AsBinary(geom) FROM sites "
                    "WHERE left(parcel_ids[1], 4) = :teryt AND site_id > :last ORDER BY site_id LIMIT :n"
                ),
                {"teryt": teryt, "last": last, "n": PAGE},
            ).all()
            updates = []
            for site_id, features, geom in rows:
                facts = buildings_patch(features, wkb.loads(bytes(geom)), layer)
                if facts:
                    updates.append({"site_id": site_id, "facts": json.dumps(facts, ensure_ascii=False)})
            if updates and not dry_run:
                session.execute(_MERGE, updates)
        stats.seen += len(rows)
        written += len(updates)
        if not rows:
            return written
        last = rows[-1][0]
