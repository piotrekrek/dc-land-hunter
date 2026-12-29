"""The 21:00-07:00 night window: a deadline across midnight, the crontab in step, and the too-late guard."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path

from dclh_pipeline.powiat_search import (
    WARSAW,
    WINDOW_END_HOUR,
    WINDOW_START_HOUR,
    next_window_end,
    too_late_to_start,
    window_closed,
)

CRONTAB = Path(__file__).resolve().parents[2] / "infra" / "crontab"
# Winter: Warsaw is UTC+1. A planner run at 21:00 on 14.12 must end at 07:00 on 15.12.
START = datetime(2026, 12, 14, 21, 0, tzinfo=WARSAW)
DEADLINE = datetime(2026, 12, 15, 7, 0, tzinfo=WARSAW)


def _warsaw(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, day, hour, minute, tzinfo=WARSAW).astimezone(UTC)


def test_the_window_is_21_to_7() -> None:
    assert (WINDOW_START_HOUR, WINDOW_END_HOUR) == (21, 7)


def test_a_planner_run_at_the_start_gets_a_deadline_at_seven_the_next_morning() -> None:
    assert next_window_end(START.astimezone(UTC), hour=WINDOW_END_HOUR) == DEADLINE.astimezone(UTC)


def test_the_deadline_is_the_same_on_both_sides_of_midnight() -> None:
    for now in (_warsaw(14, 23, 30), _warsaw(15, 0, 0), _warsaw(15, 6, 59)):
        assert next_window_end(now, hour=WINDOW_END_HOUR) == DEADLINE.astimezone(UTC)


def test_a_late_start_tonight_still_ends_at_seven() -> None:
    # The window was deployed at about 23:00 on 14.12; a planner queued by hand then must still end at 07:00.
    assert next_window_end(_warsaw(14, 23, 5), hour=WINDOW_END_HOUR) == DEADLINE.astimezone(UTC)


def test_a_job_is_closed_from_seven_on() -> None:
    payload = {"powiat": "1428", "not_after": DEADLINE.astimezone(UTC).isoformat()}
    assert window_closed(payload, _warsaw(15, 6, 59)) is False
    assert window_closed(payload, _warsaw(15, 7, 0)) is True


def test_too_late_to_start_at_half_past_six_but_not_at_half_past_eleven() -> None:
    payload = {"powiat": "1428", "not_after": DEADLINE.astimezone(UTC).isoformat()}
    usual = 7_000.0  # about two hours, a typical powiat after #241
    assert too_late_to_start(payload, _warsaw(14, 23, 30), usual) is False  # 7.5 h left
    assert too_late_to_start(payload, _warsaw(15, 6, 30), usual) is True  # 30 min left < half of 2 h


def test_the_crontab_starts_the_planner_at_the_window_start_with_its_end() -> None:
    lines = [
        ln for ln in CRONTAB.read_text().splitlines() if "plan_searches" in ln and not ln.startswith("#")
    ]
    assert len(lines) == 1
    minute, hour = lines[0].split()[:2]
    assert (int(minute), int(hour)) == (0, WINDOW_START_HOUR)
    payload = json.loads(re.search(r"--payload '(.*)'", lines[0]).group(1))  # type: ignore[union-attr]
    assert payload.get("window_end_hour", WINDOW_END_HOUR) == WINDOW_END_HOUR


def test_no_other_scheduled_job_starts_inside_the_window() -> None:
    # Only the planner, the OAuth purge (it only deletes expired rows) and the host sample (one line of text, all
    # day long) may run between 21:00 and 07:00.
    for line in CRONTAB.read_text().splitlines():
        if not line.strip() or line.startswith("#") or "plan_searches" in line or "oauth purge" in line:
            continue
        if line == "*/10 * * * * sh /app/infra/host_sample.sh":
            continue
        hour = int(line.split()[1])
        assert WINDOW_END_HOUR <= hour < WINDOW_START_HOUR, line
