"""How the `sources` report reads manifests and refresh jobs (no network, no database)."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from dclh_pipeline.config import load_sources
from dclh_pipeline.qa.scoring import ScoreSpread, text_count
from dclh_pipeline.qa.sources import ROLES, Attempt, _from_jobs, _stored, fetched, freshness, source_attempts
from dclh_pipeline.snapshots import Snapshot
from dclh_pipeline.source_refresh import REFRESHABLE

NOW = datetime(2027, 1, 20, tzinfo=UTC)
CRONTAB = (Path(__file__).parents[2] / "infra" / "crontab").read_text(encoding="utf-8")


def _snap(days: float, *, good: bool, sha: str = "a" * 64, new: bool = True) -> Snapshot:
    at = NOW - timedelta(days=days)
    return Snapshot("tauron", at, sha, Path("x"), 1, new_content=new, good=good)


def test_every_configured_source_has_a_role_and_no_role_is_left_over() -> None:
    assert set(ROLES) == {s.id for s in load_sources().sources}


def test_the_schedules_are_the_ones_in_the_crontab() -> None:
    jobs = [ln for ln in CRONTAB.splitlines() if "dclh enqueue" in ln and not ln.startswith("#")]
    for source_id, role in ROLES.items():
        if role.schedule is None:
            continue
        mine = [ln for ln in jobs if ln.startswith(role.schedule + " dclh")]
        kind = {"ru_acts": "refresh_plan_register", "rcn": "import_rcn"}.get(source_id, f'"{source_id}"')
        assert any(kind in ln for ln in mine), source_id
    listed = set(re.findall(r'"([a-z_0-9]+)"', " ".join(ln for ln in jobs if "refresh_sources" in ln))) - {
        "sources"
    }
    assert (
        listed
        == set(REFRESHABLE)
        == {s for s, r in ROLES.items() if r.delivery == "scheduled" and s != "ru_acts"}
    )


@pytest.mark.parametrize(
    ("days", "cadence", "expected"),
    [(8, "weekly", "current"), (9, "weekly", "delayed"), (15, "weekly", "stale"), (30, "monthly", "current"),
     (62, "monthly", "delayed"), (63, "monthly", "stale"), (900, "static", "current"), (900, "none", "current")],
)  # fmt: skip
def test_freshness(days: int, cadence: str, expected: str) -> None:
    assert freshness(timedelta(days=days), cadence) == expected


def test_no_age_is_no_data() -> None:
    assert freshness(None, "weekly") == "no_data"


def test_a_failed_refresh_shows_as_an_error_and_the_older_good_version_stays_in_use() -> None:
    attempts = [Attempt(NOW - timedelta(days=1), False, None, "ReadTimeout")]
    out = _stored("monthly", [_snap(20, good=True)], attempts, NOW, by_hand=False)
    assert (out["status"], out["last_error_code"]) == ("fetch_error", "source_timeout")
    assert out["older_good_version_in_use"] is True
    assert out["version_in_use"]["version"] == "a" * 12
    assert out["age_days"] == 20.0


def test_a_file_that_did_not_parse_is_not_the_version_in_use() -> None:
    history = [_snap(20, good=True), _snap(1, good=False, sha="b" * 64)]
    attempts = [Attempt(NOW - timedelta(days=1), False, None, "ValueError")]
    out = _stored("monthly", history, attempts, NOW, by_hand=False)
    assert out["status"] == "parse_error"
    assert out["latest"]["version"] == "b" * 12 and out["version_in_use"]["version"] == "a" * 12


def test_the_same_file_again_is_said_so() -> None:
    history = [_snap(40, good=True), _snap(2, good=True, new=False)]
    attempts = [Attempt(NOW - timedelta(days=2), True, 513)]
    out = _stored("monthly", history, attempts, NOW, by_hand=False)
    assert (out["status"], out["last_fetch_brought_the_same_file"]) == ("current", True)
    assert (out["records"], out["records_change"]) == (513, None)


def test_a_manual_file_is_manual_whatever_its_age() -> None:
    assert _stored("none", [_snap(400, good=True)], [], NOW, by_hand=True)["status"] == "manual"
    assert _stored("none", [], [], NOW, by_hand=True)["status"] == "no_data"


def test_refresh_jobs_are_read_per_source_even_when_one_failed() -> None:
    at = NOW
    jobs = [
        {"kind": "refresh_sources", "status": "done", "finished_at": at, "error": None,
         "summary": {"tauron": {"new_content": True, "rows": 513}}},
        {"kind": "refresh_sources", "status": "failed", "finished_at": at, "summary": {},
         "error": "RuntimeError: not refreshed (the last good data stays): "
                  "{'tauron': 'ReadTimeout: https://x'}; refreshed: ['gdos', 'prg']"},
        {"kind": "refresh_plan_register", "status": "failed", "finished_at": at, "summary": {},
         "error": "ConnectError: x"},
    ]  # fmt: skip
    got = source_attempts(jobs)
    assert [(a.ok, a.rows, a.error) for a in got["tauron"]] == [
        (True, 513, None),
        (False, None, "ReadTimeout"),
    ]
    assert got["gdos"][0].ok and got["prg"][0].ok
    assert (got["ru_acts"][0].ok, got["ru_acts"][0].error) == (False, "ConnectError")


@pytest.mark.parametrize(
    ("words", "n"),
    [
        ("W promieniu 3 km wykryto 2 trasy linii 110 kV. Niezależność zasilania wymaga potwierdzenia.", 2),
        ("W promieniu 3 km nie wykryto linii 110 kV.", 0),
        ("5 niezależnych linii 110 kV w promieniu 3 km (rezerwowanie N-1).", 5),
        ("Tylko 1 linia 110 kV w promieniu 3 km – brak rezerwy N-1.", 1),
        ("inny tekst", None),
    ],
)
def test_the_line_count_is_read_from_old_and_new_card_texts(words: str, n: int | None) -> None:
    assert text_count(words) == n


def test_the_histogram_keeps_100_apart_and_counts_missing_scores() -> None:
    spread = ScoreSpread()
    for score in (0, 4.99, 5, 99.9, 100, None):
        spread.add(score)
    out = spread.report()
    assert (out["histogram"]["0-5"], out["histogram"]["5-10"]) == (2, 1)
    assert (out["histogram"]["95-100"], out["histogram"]["100"], out["missing_score"]) == (1, 1, 1)
    assert out["population"] == 6 and out["histogram_sums_to_population"]


def test_an_empty_group_has_no_mean_instead_of_zero() -> None:
    assert ScoreSpread().report()["mean"] is None


def _run(
    kind: str, summary: dict[str, object] | None, status: str = "done", error: str | None = None
) -> dict[str, object]:
    return {"kind": kind, "status": status, "finished_at": NOW, "summary": summary, "error": error}


@pytest.mark.parametrize(
    ("source_id", "job", "got"),
    [
        ("kiug", _run("deepen", {"deepened": 0, "stopped_before": "the night window closed", "kiug_answers": {}}), None),
        ("kiug", _run("deepen", {"deepened": 0, "requested": 0}), None),  # no site to ask about
        ("kiug", _run("deepen", {"deepened": 5, "kiug_answers": {"parcel": 9, "error": 1}}), True),
        ("kimpzp", _run("deepen", {"deepened": 5, "kimpzp_answers": {"no_plan": 9}}), True),
        ("kimpzp", _run("deepen", {"deepened": 5, "kiug_answers": {"parcel": 9}, "kimpzp_answers": {"error": 9}}), False),
        ("kiug", _run("deepen", {"deepened": 0, "chunks_failed": 3}), False),
        ("kiug", _run("deepen", None, "failed", "ReadTimeout: x"), False),
        ("rcn", _run("import_rcn", {"queued": 180, "already_queued": []}), None),  # it only queued the imports
        ("rcn", _run("import_rcn", {"powiat": "0805", "transactions": 0, "land_rows": 0}), True),
    ],
)  # fmt: skip
def test_a_finished_job_is_a_download_only_when_the_source_answered(
    source_id: str, job: dict[str, object], got: bool | None
) -> None:
    assert fetched(source_id, job) is got


def test_a_skipped_night_does_not_refresh_the_date() -> None:
    old = _run("deepen", {"kiug_answers": {"parcel": 9}}) | {"finished_at": NOW - timedelta(days=30)}
    out = _from_jobs("weekly", "kiug", [old, _run("deepen", {"deepened": 0, "stopped_before": "x"})], NOW)
    assert (out["status"], out["age_days"]) == ("stale", 30.0)
    assert _from_jobs("weekly", "kiug", [_run("deepen", {"deepened": 0})], NOW)["status"] == "no_data"
