"""What every QA report shares: the read-only session, the envelope, shares, pseudonyms.

A report never holds a site id, a parcel id, a coordinate, an owner, a note, an e-mail address or a raw error.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from dclh_pipeline.db import get_engine
from dclh_pipeline.settings import get_settings

SCHEMA_VERSION = 1
ROLE = "dclh_qa"  # migration 0033: SELECT on what the reports need, nothing else
MAX_REPORT_BYTES = 5 * 1024 * 1024


@contextmanager
def qa_session(*, timeout_s: int) -> Iterator[Session]:
    """One read-only transaction as the `dclh_qa` role: every query sees the same data and none can write."""
    with sessionmaker(bind=get_engine())() as session:
        session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        session.execute(text(f"SET LOCAL statement_timeout = {int(timeout_s) * 1000}"))
        session.execute(text("SET LOCAL max_parallel_workers_per_gather = 0"))  # the site comes first
        session.execute(text(f"SET LOCAL ROLE {ROLE}"))
        try:
            yield session
        finally:
            session.rollback()


def share(n: int, of: int, of_what: str) -> dict[str, Any]:
    """A percentage that names its denominator. `pct` is null for an empty one: 0 of 0 is not 0%."""
    return {"n": n, "of": of, "of_what": of_what, "pct": round(100 * n / of, 2) if of else None}


def iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def config_version() -> str:
    """Changes when a scoring or profile rule changes."""
    folder = get_settings().config_dir
    digest = hashlib.sha256()
    for name in ("scoring.yaml", "profiles.yaml"):
        path = folder / name
        digest.update(path.read_bytes() if path.is_file() else b"")
    return digest.hexdigest()[:12]


def application_commit() -> str | None:
    """The commit that last changed this image's files (`scripts/image_revision.sh`); None in a local run."""
    return os.environ.get("DCLH_GIT_SHA") or None


def envelope(
    report: str,
    data: Any,
    *,
    generated_at: datetime,
    data_as_of: datetime | None,
    snapshot_id: str | None,
    population: int | None,
    missing: int | None,
    warnings: Sequence[str] = (),
    limitations: Sequence[str] = (),
) -> dict[str, Any]:
    commit = application_commit()
    notes = list(warnings)
    if commit is None:
        notes.append("application_commit is unknown: the image was built without DCLH_GIT_SHA")
    return {
        "report": report,
        "schema_version": SCHEMA_VERSION,
        "generated_at_utc": generated_at.isoformat(),
        "data_as_of": iso(data_as_of),
        "snapshot_id": snapshot_id,
        "application_commit": commit,
        "scoring_config_version": config_version(),
        "population_count": population,
        "missing_count": missing,
        "coverage_pct": (
            None if not population or missing is None else round(100 * (population - missing) / population, 2)
        ),
        "warnings": notes,
        "limitations": list(limitations),
        "data": data,
    }


def qa_dir() -> Path:
    return get_settings().data_dir / "qa"


def pseudonym_key(folder: Path) -> bytes:
    """The secret behind the pseudonyms, made once on the server and never shown."""
    path = folder / "pseudonym.key"
    if not path.is_file():
        folder.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as fh:
            fh.write(secrets.token_bytes(32))
    return path.read_bytes()


def pseudonym(key: bytes, site_id: str) -> str:
    """The same site has the same name in every report, and nobody without the key can go back to it."""
    return "L-" + hmac.new(key, site_id.encode(), hashlib.sha256).hexdigest()[:12]


def write_report(folder: Path, report: dict[str, Any]) -> Path:
    """`latest/<name>.json`, replaced in one step, so a reader never sees half a file."""
    body = json.dumps(report, ensure_ascii=False, indent=1, allow_nan=False).encode()
    if len(body) > MAX_REPORT_BYTES:
        raise ValueError(f"report {report['report']} is {len(body)} bytes, over {MAX_REPORT_BYTES}")
    target = folder / "latest" / f"{report['report']}.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".tmp")
    tmp.write_bytes(body)
    tmp.replace(target)
    return target
