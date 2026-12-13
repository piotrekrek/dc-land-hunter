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
