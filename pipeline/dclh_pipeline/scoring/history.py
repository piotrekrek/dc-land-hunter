"""What changed in a powiat's kept sites between two searches: the rows `write_sites` adds to `site_history`.

Only kept standard sites are tracked (`kind = 'standard' AND NOT excluded`, what the list shows). A site that
becomes excluded counts as dropped, and one that stops being excluded as new.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

SCORE_DECIMALS = 1  # scores are compared rounded, so float noise never writes a row
VERDICTS = ("verdict_built", "verdict_container", "verdict_pse100")

_OLD = text(
    """
    SELECT site_id, score, verdict_built, verdict_container, verdict_pse100 FROM sites
    WHERE (powiat = :powiat OR joined_powiats @> ARRAY[:powiat]) AND kind = 'standard' AND NOT excluded
    """
)
_INSERT = text(
    """
    INSERT INTO site_history (
        site_id, event, powiat, area_ha, estimated_mw, score, verdict_built, verdict_container,
        verdict_pse100, prev_score, prev_verdict_built, prev_verdict_container, prev_verdict_pse100, scored_at
    ) VALUES (
        :site_id, :event, :powiat, :area_ha, :estimated_mw, :score, :verdict_built, :verdict_container,
        :verdict_pse100, :prev_score, :prev_verdict_built, :prev_verdict_container, :prev_verdict_pse100,
        :scored_at
    )
    """
)
# The gmina of a dropped site: its row is deleted right after, so it is looked up now.
_DROPPED = text(
    """
    INSERT INTO site_history (
        site_id, event, powiat, gmina, area_ha, estimated_mw, score, verdict_built, verdict_container,
        verdict_pse100, scored_at
    )
    SELECT s.site_id, 'dropped', s.powiat, g.name, s.area_ha, s.estimated_mw, s.score, s.verdict_built,
           s.verdict_container, s.verdict_pse100, :scored_at
    FROM sites s
    LEFT JOIN admin_units g ON g.level = 'gmina' AND ST_Covers(g.geom, ST_PointOnSurface(s.geom))
    WHERE s.site_id = ANY(:ids)
    """
)


_KEPT = "kind = 'standard' AND NOT excluded"
_SHOWN = text(
    """
    INSERT INTO site_history (
        site_id, event, powiat, area_ha, estimated_mw, score, verdict_built, verdict_container,
        verdict_pse100, scored_at
    )
    SELECT site_id, 'new', powiat, area_ha, estimated_mw, score, verdict_built, verdict_container,
           verdict_pse100, :scored_at
    FROM sites WHERE site_id = ANY(:ids)
    """
)


def kept(row: Mapping[str, Any]) -> bool:
    return row["kind"] == "standard" and not row["excluded"]


def _score(value: float) -> float:
    return round(float(value), SCORE_DECIMALS)


def diff(
    old: Mapping[str, Any], new_rows: Iterable[Mapping[str, Any]]
) -> tuple[list[dict[str, Any]], list[str]]:
    """Events for new and changed sites, and the ids that dropped. `old` maps site_id to the previous row."""
    events: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in new_rows:
        if not kept(row):
            continue
        seen.add(row["site_id"])
        before = old.get(row["site_id"])
        event = {k: row[k] for k in ("site_id", "powiat", "area_ha", "estimated_mw", "score", *VERDICTS)} | {
            "prev_score": None,
            "prev_verdict_built": None,
            "prev_verdict_container": None,
            "prev_verdict_pse100": None,
        }
        if before is None:
            events.append(event | {"event": "new"})
        elif _score(before["score"]) != _score(row["score"]) or any(
            before[v] is not None and before[v] != row[v]  # no verdict stored yet is not a change of verdict
            for v in VERDICTS
        ):
            events.append(
                event
                | {
                    "event": "changed",
                    "prev_score": before["score"],
                    "prev_verdict_built": before["verdict_built"],
                    "prev_verdict_container": before["verdict_container"],
                    "prev_verdict_pse100": before["verdict_pse100"],
                }
            )
    return events, sorted(set(old) - seen)


def record(
    session: Session, new_rows: Sequence[Mapping[str, Any]], *, powiat: str, scored_at: datetime
) -> None:
    """Write the events of one powiat's re-search, with the sites it shares with a neighbour. Call before the
    old rows are deleted.

    One indexed read of the powiat's kept rows; nothing is written when nothing changed.
    """
    old = {r["site_id"]: r for r in session.execute(_OLD, {"powiat": powiat}).mappings()}
    events, dropped = diff(old, new_rows)
    if events:
        session.execute(_INSERT, [{**e, "scored_at": scored_at} for e in events])
    if dropped:
        session.execute(_DROPPED, {"ids": dropped, "scored_at": scored_at})


_OLD_OF = text(
    """
    SELECT site_id, score, verdict_built, verdict_container, verdict_pse100 FROM sites
    WHERE site_id = ANY(:ids) AND kind = 'standard' AND NOT excluded
    """
)


def record_changes(session: Session, new_rows: Sequence[Mapping[str, Any]], *, scored_at: datetime) -> None:
    """Write the events of a deepening: only for the given sites, the rest of their powiat is untouched.

    Same rules as `record`, but a site missing from `new_rows` is not "dropped"; only one that is excluded in
    its new row is. Call before the rows are updated. `new_rows` carry `powiat`, `kind` and `excluded` too.
    """
    by_powiat: dict[str, list[Mapping[str, Any]]] = {}
    for row in new_rows:
        by_powiat.setdefault(row["powiat"], []).append(row)
    for _, rows in sorted(by_powiat.items()):
        ids = [r["site_id"] for r in rows]
        old = {r["site_id"]: r for r in session.execute(_OLD_OF, {"ids": ids}).mappings()}
        events, dropped = diff(old, rows)
        if events:
            session.execute(_INSERT, [{**e, "scored_at": scored_at} for e in events])
        if dropped:
            session.execute(_DROPPED, {"ids": dropped, "scored_at": scored_at})


def kept_ids(session: Session, powiats: Collection[str]) -> set[str]:
    """The kept sites of these powiats, without the sites joined across a border."""
    sql = f"SELECT site_id FROM sites WHERE powiat = ANY(:powiats) AND joined_powiats IS NULL AND {_KEPT}"
    return {str(i) for i in session.execute(text(sql), {"powiats": sorted(powiats)}).scalars()}


def record_visibility(
    session: Session, before: Collection[str], powiats: Collection[str], *, scored_at: datetime
) -> None:
    """Write the events of sites hidden or shown again since `before` (`kept_ids`) without a new score."""
    after = kept_ids(session, powiats)
    if dropped := sorted(set(before) - after):
        session.execute(_DROPPED, {"ids": dropped, "scored_at": scored_at})
    if shown := sorted(after - set(before)):
        session.execute(_SHOWN, {"ids": shown, "scored_at": scored_at})
