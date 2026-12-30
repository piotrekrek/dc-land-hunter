"""Local retention of scripts/backup_db.sh, run with a stub `docker` so no database or R2 is needed."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "backup_db.sh"
OLD = [f"dclh-nightly-2020010{day}-0715.dump" for day in (1, 2, 3, 4)]

# pg_dump prints a body, pg_restore --list accepts it, r2-put exits with $STUB_R2.
STUB = """#!/usr/bin/env bash
case "$*" in
  *r2-put*) exit "$STUB_R2" ;;
  *pg_restore*) cat >/dev/null; exit "$STUB_RESTORE" ;;
  *pg_dump*) echo dump ;;
esac
"""


def run(tmp_path: Path, *, r2: int, restore: int = 0, **env: str) -> tuple[int, list[str]]:
    bin_dir, backups = tmp_path / "bin", tmp_path / "backups"
    bin_dir.mkdir()
    backups.mkdir()
    docker = bin_dir / "docker"
    docker.write_text(STUB)
    docker.chmod(0o755)
    for name in [*OLD, "before-migration.dump"]:
        (backups / name).write_text("old")
    clean = {k: v for k, v in os.environ.items() if k not in {"KEEP", "R2_KEEP", "R2_UPLOAD"}}
    done = subprocess.run(
        ["bash", str(SCRIPT)],
        env={
            **clean,
            "PATH": f"{bin_dir}:{os.environ['PATH']}",
            "BACKUP_DIR": str(backups),
            "STUB_R2": str(r2),
            "STUB_RESTORE": str(restore),
            **env,
        },
        capture_output=True,
        text=True,
        timeout=30,
    )
    return done.returncode, sorted(p.name for p in backups.iterdir())


def test_only_the_new_dump_stays_once_r2_has_it(tmp_path: Path) -> None:
    code, left = run(tmp_path, r2=0)
    assert code == 0
    assert left[0] == "before-migration.dump"  # made by hand, never rotated
    assert len(left) == 2 and left[1] not in OLD


@pytest.mark.parametrize(("r2", "code"), [(1, 1), (3, 0)])  # failed upload, R2 not configured
def test_three_dumps_stay_without_a_copy_in_r2(tmp_path: Path, r2: int, code: int) -> None:
    got, left = run(tmp_path, r2=r2)
    assert got == code
    assert [n for n in left if n in OLD] == OLD[2:]
    assert len(left) == 4


def test_three_dumps_stay_when_the_upload_is_skipped(tmp_path: Path) -> None:
    _, left = run(tmp_path, r2=0, R2_UPLOAD="0")
    assert [n for n in left if n in OLD] == OLD[2:]


def test_keep_from_the_environment_still_counts(tmp_path: Path) -> None:
    _, left = run(tmp_path, r2=1, KEEP="4")
    assert [n for n in left if n in OLD] == OLD[1:]


def test_an_unreadable_dump_deletes_nothing(tmp_path: Path) -> None:
    code, left = run(tmp_path, r2=0, restore=1)
    assert code != 0
    assert left == ["before-migration.dump", *OLD]
