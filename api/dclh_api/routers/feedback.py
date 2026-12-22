"""Site feedback ("Zgłoś błąd"): reports that the search got a site wrong (PLAN.md, "Site feedback").

A report is a signal for the team. Only an admin's confirmation of a `built_up` report touches a score: the
site loses its points and leaves the lists (`dclh_pipeline/built_up.py`). The per-site endpoints live in
`sites.py` (they need the site row for the snapshot) and use the helpers below.
"""

from __future__ import annotations

import csv
import io
import json
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import CursorResult, RowMapping, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from dclh_api.deps import db_session
from dclh_api.schemas import FeedbackOut, FeedbackPage, FeedbackReason, FeedbackStatus, FeedbackStatusBody
from dclh_api.security import admin_user, current_user
from dclh_pipeline import built_up
from dclh_pipeline.db.models import UserRow

router = APIRouter(tags=["feedback"], dependencies=[Depends(current_user)])

_SELECT = (
    "SELECT f.id, f.site_id, f.reason, f.comment, f.snapshot, f.status, f.created_at, f.created_by, "
    "f.resolved_at, u.email AS author_email FROM site_feedback f LEFT JOIN users u ON u.id = f.created_by"
)
FINAL_STATUSES = ("confirmed", "rejected", "fixed")


def _unavailable() -> HTTPException:
    return HTTPException(503, "Baza danych jest niedostępna.")


def _out(row: RowMapping, user: UserRow) -> FeedbackOut:
    mine = row["created_by"] is not None and row["created_by"] == user.id
    return FeedbackOut(**row, can_delete=mine or user.role == "admin")


def build_snapshot(row: RowMapping) -> dict[str, Any]:
    """The site as the reporter saw it. `site_id` hashes the parcel set, so a later search can give the same
    land a new id; this keeps the report usable (e.g. built-up share of the `built_up` reports)."""
    built = (row["detail"].get("features") or {}).get("built_up_pct") or {}
    return {
        "parcel_ids": list(row["parcel_ids"]),
        "teryt": row.get("powiat_teryt"),
        "powiat": row.get("powiat"),
        "gmina": row.get("gmina"),
        "area_ha": row["area_ha"],
        "score": row["score"],
        "verdict_built": row.get("verdict_built"),
        "verdict_container": row.get("verdict_container"),
        "scored_at": row["scored_at"].isoformat(),
        "built_up_pct": built.get("value"),
        "lon": row["lon"],
        "lat": row["lat"],
    }


def insert_feedback(
    session: Session, site_id: str, reason: str, comment: str | None, snapshot: dict[str, Any], user: UserRow
) -> FeedbackOut:
    try:
        new_id = session.execute(
            text(
                "INSERT INTO site_feedback (site_id, reason, comment, snapshot, created_by) "
                "VALUES (:s, :r, :c, CAST(:snap AS jsonb), :u) RETURNING id"
            ),
            {"s": site_id, "r": reason, "c": comment, "snap": json.dumps(snapshot), "u": user.id},
        ).scalar_one()
        session.commit()
        row = session.execute(text(f"{_SELECT} WHERE f.id = :i"), {"i": new_id}).mappings().one()
    except SQLAlchemyError as exc:
        raise _unavailable() from exc
    return _out(row, user)


def list_for_site(session: Session, site_id: str, user: UserRow) -> list[FeedbackOut]:
    try:
        rows = session.execute(
            text(f"{_SELECT} WHERE f.site_id = :s ORDER BY f.created_at DESC, f.id DESC"), {"s": site_id}
        ).mappings()
        return [_out(r, user) for r in rows]
    except SQLAlchemyError as exc:
        raise _unavailable() from exc


def open_summary(session: Session, site_id: str) -> tuple[int, str | None]:
    """Open ("new") reports of the site and the most frequent reason among them (ties: the older reason)."""
    rows = session.execute(
        text(
            "SELECT reason, count(*) AS n FROM site_feedback WHERE site_id = :s AND status = 'new' "
            "GROUP BY reason ORDER BY n DESC, min(created_at), reason"
        ),
        {"s": site_id},
    ).all()
    return sum(n for _, n in rows), (rows[0][0] if rows else None)


def _filters(status: str | None, reason: str | None) -> tuple[str, dict[str, Any]]:
    clauses, params = [], {}
    if status:
        clauses.append("f.status = :status")
        params["status"] = status
    if reason:
        clauses.append("f.reason = :reason")
        params["reason"] = reason
    return (" WHERE " + " AND ".join(clauses) if clauses else ""), params


@router.get("/feedback", response_model=FeedbackPage)
def list_feedback(
    session: Annotated[Session, Depends(db_session)],
    user: Annotated[UserRow, Depends(current_user)],
    status: FeedbackStatus | None = None,
    reason: FeedbackReason | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> FeedbackPage:
    where, params = _filters(status, reason)
    try:
        total = session.execute(text(f"SELECT count(*) FROM site_feedback f{where}"), params).scalar_one()
        rows = session.execute(
            text(f"{_SELECT}{where} ORDER BY f.created_at DESC, f.id DESC LIMIT :limit OFFSET :offset"),
            {**params, "limit": limit, "offset": offset},
        ).mappings()
        return FeedbackPage(items=[_out(r, user) for r in rows], total=total)
    except SQLAlchemyError as exc:
        raise _unavailable() from exc


def _cell(value: object) -> str:
    """One CSV cell; text starting with = + - @ would run as an Excel formula, so it gets a quote prefix."""
    out = "" if value is None else str(value)
    return "'" + out if out[:1] in ("=", "+", "-", "@", "\t", "\r") else out


@router.get("/feedback.csv", response_class=Response, responses={200: {"content": {"text/csv": {}}}})
def export_feedback(
    session: Annotated[Session, Depends(db_session)],
    status: FeedbackStatus | None = None,
    reason: FeedbackReason | None = None,
) -> Response:
    """UTF-8 with a BOM and `;` as the separator, so Excel opens the Polish characters and columns right."""
    where, params = _filters(status, reason)
    try:
        rows = (
            session.execute(text(f"{_SELECT}{where} ORDER BY f.created_at DESC, f.id DESC"), params)
            .mappings()
            .all()
        )
    except SQLAlchemyError as exc:
        raise _unavailable() from exc
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=";", lineterminator="\r\n")
    writer.writerow(
        ["id", "data", "site_id", "powiat", "gmina", "powód", "opis", "status", "autor", "powierzchnia_ha",
         "wynik", "zabudowa_proc", "lon", "lat"]
    )  # fmt: skip
    for r in rows:
        snap = r["snapshot"]
        writer.writerow(
            [_cell(v) for v in (
                r["id"], r["created_at"].date().isoformat(), r["site_id"], snap.get("powiat"),
                snap.get("gmina"), r["reason"], r["comment"], r["status"], r["author_email"],
                snap.get("area_ha"), snap.get("score"), snap.get("built_up_pct"), snap.get("lon"),
                snap.get("lat"),
            )]
        )  # fmt: skip
    return Response(
        "\ufeff" + buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="zgloszenia-bledow.csv"'},
    )


@router.patch("/feedback/{feedback_id}", response_model=FeedbackOut)
def set_feedback_status(
    feedback_id: int,
    body: FeedbackStatusBody,
    session: Annotated[Session, Depends(db_session)],
    admin: Annotated[UserRow, Depends(admin_user)],
) -> FeedbackOut:
    final = body.status in FINAL_STATUSES
    try:
        result: CursorResult[Any] = session.execute(  # type: ignore[assignment]
            text(
                "UPDATE site_feedback SET status = :st, resolved_at = CASE WHEN :final THEN now() END, "
                "resolved_by = CASE WHEN :final THEN :u END WHERE id = :i"
            ),
            {"st": body.status, "final": final, "u": admin.id, "i": feedback_id},
        )
        if not result.rowcount:
            raise HTTPException(404, "Nie ma takiego zgłoszenia.")
        built_up.sync(session)  # the decision and its effect are one transaction
        session.commit()
        row = session.execute(text(f"{_SELECT} WHERE f.id = :i"), {"i": feedback_id}).mappings().one()
    except SQLAlchemyError as exc:
        raise _unavailable() from exc
    return _out(row, admin)


@router.delete("/feedback/{feedback_id}", status_code=204)
def delete_feedback(
    feedback_id: int,
    session: Annotated[Session, Depends(db_session)],
    user: Annotated[UserRow, Depends(current_user)],
) -> Response:
    """Hard delete (the text may hold personal data). The author or an admin; idempotent on a missing row."""
    try:
        author = session.execute(
            text("SELECT created_by FROM site_feedback WHERE id = :i"), {"i": feedback_id}
        ).first()
        if author is not None:
            if user.role != "admin" and (author[0] is None or author[0] != user.id):
                raise HTTPException(403, "Zgłoszenie może usunąć jego autor lub administrator.")
            session.execute(text("DELETE FROM site_feedback WHERE id = :i"), {"i": feedback_id})
            built_up.sync(session)  # a confirmed report that is gone no longer holds its site
            session.commit()
    except SQLAlchemyError as exc:
        raise _unavailable() from exc
    return Response(status_code=204)
