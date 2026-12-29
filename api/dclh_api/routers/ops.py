"""Job health for admins: what the worker ran, what failed and which powiats are stuck."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import AwareDatetime, BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session

from dclh_api.deps import db_session
from dclh_api.security import admin_user
from dclh_pipeline.db.models import UserRow
from dclh_pipeline.job_outcome import Outcome, job_outcome

router = APIRouter(tags=["ops"], dependencies=[Depends(admin_user)])

RECENT_JOBS = 50
ERROR_CHARS = 300  # enough to name the exception and its first detail; the full text stays in the database


class JobCounts(BaseModel):
    """`pending` and `running` count every such job; `done` and `failed` only the last 24 hours."""

    pending: int = 0
    running: int = 0
    done: int = 0
    failed: int = 0


class JobItem(BaseModel):
    id: int
    kind: str
    status: str
    powiat: str | None
    powiat_name: str | None
    requested_by: str | None
    created_at: datetime
    finished_at: datetime | None
    error: str | None
    # A search the worker took after the night window had closed: it did nothing and is not an attempt.
    skipped: bool = False
    # What the job really did (`job_outcome.py`): "done" above also covers a search the night window cut off.
    outcome: Outcome = "completed"
    reason_code: str | None = None
    stopped_before: str | None = None


class FailingPowiat(BaseModel):
    """A powiat whose most recent search job failed, so its sites are going stale."""

    teryt: str
    name: str | None
    failed_at: datetime | None
    error: str | None


class OpsJobs(BaseModel):
    counts: JobCounts
    failing_powiats: list[FailingPowiat]
    # What the nav badge shows: failing powiats plus failed jobs of the last 24 h that are not searches
    # (a failed search is already counted through its powiat).
    attention: int
    recent: list[JobItem]
    # Newest failure time the signed-in account has seen; None until it opened the page (migration 0023).
    seen_at: datetime | None = None


class JobsSeenIn(BaseModel):
    """`up_to`: the newest failure time the page showed. Omitted, the server's clock is used."""

    up_to: AwareDatetime | None = None


class JobsSeenOut(BaseModel):
    seen_at: datetime


_COUNTS = text(
    """
    SELECT status, count(*) AS n FROM jobs
    WHERE status IN ('pending', 'running') OR created_at > now() - interval '24 hours'
    GROUP BY status
    """
)

_FAILING_POWIATS = text(
    """
    SELECT l.teryt, a.name, l.finished_at AS failed_at, left(l.error, :chars) AS error
    FROM (
        SELECT DISTINCT ON (j.payload->>'powiat')
               j.payload->>'powiat' AS teryt, j.status, j.finished_at, j.error
        FROM jobs j
        LEFT JOIN runs r ON r.id = j.run_id
        WHERE j.kind = 'search' AND j.payload ? 'powiat' AND j.status IN ('done', 'failed')
          AND NOT COALESCE(r.summary ? 'skipped', false)  -- it saved nothing: the failure stands
        ORDER BY j.payload->>'powiat', j.created_at DESC
    ) l
    LEFT JOIN admin_units a ON a.level = 'powiat' AND a.teryt = l.teryt
    WHERE l.status = 'failed'
    ORDER BY l.teryt
    """
)

_FAILED_OTHER_24H = text(
    """
    SELECT count(*) FROM jobs
    WHERE status = 'failed' AND kind <> 'search' AND created_at > now() - interval '24 hours'
    """
)

_RECENT = text(
    """
    SELECT j.id, j.kind, j.status, j.payload->>'powiat' AS powiat, a.name AS powiat_name,
           j.requested_by, j.created_at, j.finished_at, left(j.error, :chars) AS error,
           COALESCE(r.summary ? 'skipped', false) AS skipped, r.summary, j.error AS full_error
    FROM jobs j
    LEFT JOIN runs r ON r.id = j.run_id
    LEFT JOIN admin_units a ON a.level = 'powiat' AND a.teryt = j.payload->>'powiat'
    ORDER BY j.id DESC
    LIMIT :limit
    """
)


def _job_item(row: dict[str, Any]) -> JobItem:
    did = job_outcome(row["kind"], row["status"], row.pop("summary"), row.pop("full_error"))
    return JobItem(**row, outcome=did.outcome, reason_code=did.reason_code, stopped_before=did.stopped_before)


@router.get("/ops/jobs", response_model=OpsJobs)
def job_health(
    session: Annotated[Session, Depends(db_session)], user: Annotated[UserRow, Depends(admin_user)]
) -> OpsJobs:
    """Admin only. Read-only view of the `jobs` table; `search_runs` is not used because a failed search
    rolls back and never updates it."""
    counts = JobCounts(**{status: int(n) for status, n in session.execute(_COUNTS)})
    failing = [
        FailingPowiat(**row) for row in session.execute(_FAILING_POWIATS, {"chars": ERROR_CHARS}).mappings()
    ]
    other_failed = int(session.execute(_FAILED_OTHER_24H).scalar_one())
    recent = [
        _job_item(dict(row))
        for row in session.execute(_RECENT, {"chars": ERROR_CHARS, "limit": RECENT_JOBS}).mappings()
    ]
    seen_at = session.execute(_SEEN_AT, {"email": user.email}).scalar_one_or_none()
    return OpsJobs(
        counts=counts,
        failing_powiats=failing,
        attention=len(failing) + other_failed,
        recent=recent,
        seen_at=seen_at,
    )


_SEEN_AT = text("SELECT jobs_seen_at FROM users WHERE email = :email")

# Never moves backwards (two tabs, an old response arriving late) and never into the future.
_MARK_SEEN = text(
    """
    UPDATE users
    SET jobs_seen_at = GREATEST(COALESCE(jobs_seen_at, '-infinity'), LEAST(COALESCE(:up_to, now()), now()))
    WHERE email = :email
    RETURNING jobs_seen_at
    """
)


@router.post("/ops/jobs/seen", response_model=JobsSeenOut)
def mark_jobs_seen(
    body: JobsSeenIn,
    session: Annotated[Session, Depends(db_session)],
    user: Annotated[UserRow, Depends(admin_user)],
) -> JobsSeenOut:
    """Admin only. Records, for this account, that failures up to `up_to` were seen, so the nav badge clears
    on every device. The client reports the newest failure time it displayed (not "now"), so a failure that
    happens between loading the page and this call still raises the badge; the value is capped at now."""
    seen = session.execute(_MARK_SEEN, {"up_to": body.up_to, "email": user.email}).scalar_one()
    session.commit()
    return JobsSeenOut(seen_at=seen)
