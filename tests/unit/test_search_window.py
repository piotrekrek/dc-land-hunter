"""A search that runs past the night window stops between steps, without writing anything or counting an attempt."""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import MagicMock

import pytest

from dclh_pipeline import jobs
from dclh_pipeline.jobs import _job_search
from dclh_pipeline.powiat_search import not_after_of
from dclh_pipeline.search import SearchDeadlineError


class _FrozenDatetime:
    def __init__(self, now: datetime) -> None:
        self._now = now

    def now(self, tz: object = None) -> datetime:
        return self._now


def test_a_search_stopped_by_the_window_is_skipped_not_failed_and_not_an_attempt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: list[object] = []

    def stopped(teryt: str, *args: object, not_after: object = None, **kwargs: object) -> None:
        asked.append(not_after)
        raise SearchDeadlineError("KIMPZP and KIUG sampling")

    def forbidden(*args: object, **kwargs: object) -> None:
        raise AssertionError("a window stop must not record an attempt")

    monkeypatch.setattr(jobs, "search_powiat", stopped)
    monkeypatch.setattr(jobs, "session_scope", forbidden)
    monkeypatch.setattr(jobs, "record_attempt", forbidden)
    monkeypatch.setattr(jobs, "write_sites", forbidden)
    monkeypatch.setattr(jobs, "datetime", _FrozenDatetime(datetime(2026, 12, 11, 2, 0, tzinfo=UTC)))
    result = _job_search(MagicMock(), {"powiat": "1404", "not_after": "2026-12-11T04:00:00+00:00"})
    assert result == {
        "powiat": "1404",
        "skipped": "after the night window closed",
        "stopped_before": "KIMPZP and KIUG sampling",
    }
    assert asked == [datetime(2026, 12, 11, 4, 0, tzinfo=UTC)]  # the deadline reached the search


def test_a_job_without_a_deadline_has_none_to_pass_on() -> None:
    assert not_after_of({"powiat": "1404"}) is None
    assert not_after_of({"not_after": "2026-12-11T04:00:00+00:00"}) == datetime(2026, 12, 11, 4, tzinfo=UTC)


def test_the_summary_says_when_the_ru_budget_ran_out() -> None:
    from dclh_pipeline.jobs import search_summary
    from dclh_pipeline.powiat_search import PowiatSearch
    from dclh_pipeline.search import SearchReport, SearchResult

    ru = {
        "exhausted": True,
        "reason": "time budget of 2100 s used up",
        "tiles_fetched": 3,
        "tiles_skipped": 9,
    }
    found = PowiatSearch(
        teryt="1404",
        name="powiat gostyniński",
        result=SearchResult([], SearchReport()),
        scored_at=datetime(2026, 12, 11, tzinfo=UTC),
        seconds=5.0,
        ru=ru,
    )
    summary = search_summary(found, sites=0)
    assert summary["ru_budget_exhausted"] is True and summary["ru"] == ru


def test_a_late_start_is_judged_against_how_long_the_powiat_usually_takes() -> None:
    from dclh_pipeline.powiat_search import too_late_to_start

    payload = {"powiat": "1428", "not_after": "2026-12-14T04:00:00+00:00"}
    usual = 8_000.0  # a search that took 2.2 h
    # 1607 started at 03:35 UTC with 25 minutes left: clearly too short.
    assert too_late_to_start(payload, datetime(2026, 12, 14, 3, 35, tzinfo=UTC), usual) is True
    # Half of the usual time left is still worth a start (the sampling answers are cached for the next night).
    assert too_late_to_start(payload, datetime(2026, 12, 14, 2, 50, tzinfo=UTC), usual) is False
    # No history, or no deadline (a manual search): never judged too late.
    assert too_late_to_start(payload, datetime(2026, 12, 14, 3, 59, tzinfo=UTC), None) is False
    assert too_late_to_start({"powiat": "1428"}, datetime(2026, 12, 14, 3, 59, tzinfo=UTC), usual) is False


def test_expected_seconds_is_the_powiats_last_success_else_the_median(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from dclh_pipeline.powiat_search import expected_seconds

    session = MagicMock()
    session.execute.return_value.all.return_value = [("1406", 8743.0), ("1420", 8025.0), ("1425", 12884.0)]
    assert expected_seconds(session, "1420") == 8025.0
    assert expected_seconds(session, "1428") == 8743.0  # never searched: the median of the others
    session.execute.return_value.all.return_value = []
    assert expected_seconds(session, "1428") is None


def test_a_job_that_is_too_late_to_start_is_skipped_without_searching(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def forbidden(*args: object, **kwargs: object) -> None:
        raise AssertionError("must not search")

    monkeypatch.setattr(jobs, "search_powiat", forbidden)
    monkeypatch.setattr(jobs, "expected_seconds", lambda _s, _t: 8_000.0)
    monkeypatch.setattr(jobs, "datetime", _FrozenDatetime(datetime(2026, 12, 14, 3, 35, tzinfo=UTC)))
    result = _job_search(MagicMock(), {"powiat": "1428", "not_after": "2026-12-14T04:00:00+00:00"})
    assert result == {"powiat": "1428", "skipped": "too little time left in the night window"}
