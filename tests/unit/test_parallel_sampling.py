"""KIMPZP and KIUG sampled at the same time: they overlap, a failure stops both, and each host keeps its interval."""

from __future__ import annotations

import itertools
import threading
import time
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path

import httpx
import pytest

from dclh_pipeline.http import PoliteClient
from dclh_pipeline.response_cache import ResponseCache
from dclh_pipeline.search import SamplingAbortedError, _sample_concurrently


def test_the_two_samplers_run_at_the_same_time() -> None:
    # Each sampler waits until the other one has started: run one after the other, the barrier times out.
    both_running = threading.Barrier(2, timeout=5)
    seconds: dict[str, float] = {}

    def zoning() -> str:
        both_running.wait()
        return "zoning"

    def soil() -> str:
        both_running.wait()
        return "soil"

    assert _sample_concurrently(zoning, soil, seconds, None) == ("zoning", "soil")
    assert set(seconds) == {"kimpzp", "kiug"}


def test_a_missing_sampler_is_skipped() -> None:
    assert _sample_concurrently(None, lambda: 3, {}, None) == (None, 3)
    assert _sample_concurrently(lambda: 1, None, {}, None) == (1, None)


def test_a_failing_sampler_stops_the_other_and_its_error_is_raised() -> None:
    aborted = threading.Event()
    soil_ended = threading.Event()
    seconds: dict[str, float] = {}

    def zoning() -> None:
        raise ValueError("KIMPZP broke")

    def soil() -> None:
        try:
            for _ in range(500):  # a long KIUG run that checks before each point, like `stop_sampling`
                if aborted.is_set():
                    raise SamplingAbortedError("the other sampler failed")
                time.sleep(0.01)
            raise AssertionError("KIUG was never told to stop")
        finally:
            soil_ended.set()

    with pytest.raises(ValueError, match="KIMPZP broke"):
        _sample_concurrently(zoning, soil, seconds, aborted.set)
    # Both threads have ended before the error reaches the caller: nothing keeps running behind its back.
    assert soil_ended.is_set()
    assert set(seconds) == {"kimpzp", "kiug"}


class LateClock:
    """A fake clock whose sleeps end late, as on a busy machine: every other one by 0.8 s. Nothing really waits."""

    def __init__(self) -> None:
        self.now = 0.0
        self.woke: list[float] = []
        self._lock = threading.Lock()

    def __call__(self) -> float:
        with self._lock:
            return self.now

    def sleep(self, seconds: float) -> None:
        with self._lock:
            self.now += seconds + (0.8 if len(self.woke) % 2 == 0 else 0.0)
            self.woke.append(self.now)


def _client(clock: Callable[[], float], sleep: Callable[[float], None]) -> PoliteClient:
    return PoliteClient(
        user_agent="test",
        rate_limit_per_s=1.0,
        respect_robots=False,
        transport=httpx.MockTransport(lambda request: httpx.Response(200, text="ok")),
        clock=clock,
        sleep=sleep,
    )


def test_a_late_wake_up_does_not_shorten_the_next_gap() -> None:
    clock = LateClock()
    sent: list[float] = []
    client = _client(clock, clock.sleep)
    for i in range(6):
        client.get(f"https://a.example/{i}")
        sent.append(clock.now)
    assert min(b - a for a, b in itertools.pairwise(sent)) >= 1.0 - 1e-9


def test_one_host_keeps_its_interval_across_threads() -> None:
    clock = LateClock()
    client = _client(clock, clock.sleep)
    start = threading.Barrier(3, timeout=5)

    def ask() -> None:
        start.wait()
        for i in range(5):
            client.get(f"https://a.example/{threading.get_ident()}/{i}")

    threads = [threading.Thread(target=ask) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)
    # The first request goes at once, each of the other 14 after one sleep; only sleeps move the clock.
    assert len(clock.woke) == 14
    assert min(b - a for a, b in itertools.pairwise([0.0, *clock.woke])) >= 1.0 - 1e-9


def test_two_hosts_do_not_wait_for_each_other() -> None:
    a_sleeps, let_a_go = threading.Event(), threading.Event()

    def sleep(_: float) -> None:
        a_sleeps.set()
        assert let_a_go.wait(timeout=10)

    client = _client(lambda: 0.0, sleep)
    client.get("https://a.example/1")
    a = threading.Thread(target=client.get, args=("https://a.example/2",))
    a.start()
    assert a_sleeps.wait(timeout=10)
    b = threading.Thread(target=client.get, args=("https://b.example/1",))
    b.start()
    b.join(timeout=5)
    try:
        assert not b.is_alive()  # b went out while a was still held back
        assert a.is_alive()
    finally:
        let_a_go.set()
        a.join(timeout=10)


def test_the_cache_counts_every_lookup_from_several_threads(tmp_path: Path) -> None:
    cache = ResponseCache(tmp_path, timedelta(days=1))

    def miss() -> None:
        for i in range(2000):
            cache.get(f"{i:064x}", "https://a.example/")

    threads = [threading.Thread(target=miss) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert (cache.hits, cache.misses) == (0, 8000)
