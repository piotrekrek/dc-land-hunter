"""KIMPZP and KIUG sampled at the same time: they overlap, a failure stops both, and each host keeps its interval."""

from __future__ import annotations

import itertools
import threading
import time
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


def _client(times: dict[str, list[float]], lock: threading.Lock, rate: float) -> PoliteClient:
    def handler(request: httpx.Request) -> httpx.Response:
        with lock:
            times.setdefault(request.url.host, []).append(time.monotonic())
        return httpx.Response(200, text="ok")

    return PoliteClient(
        user_agent="test", rate_limit_per_s=rate, respect_robots=False, transport=httpx.MockTransport(handler)
    )


def test_one_host_keeps_its_interval_across_threads() -> None:
    times: dict[str, list[float]] = {}
    client = _client(times, threading.Lock(), rate=20.0)  # 50 ms apart

    def ask(n: int) -> None:
        for i in range(n):
            client.get(f"https://a.example/{threading.get_ident()}/{i}")

    threads = [threading.Thread(target=ask, args=(5,)) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    stamps = sorted(times["a.example"])
    assert len(stamps) == 15
    gaps = [b - a for a, b in itertools.pairwise(stamps)]
    assert min(gaps) >= 0.045  # 50 ms, less a little for timer granularity


def test_two_hosts_do_not_wait_for_each_other() -> None:
    times: dict[str, list[float]] = {}
    client = _client(times, threading.Lock(), rate=10.0)  # 100 ms apart per host

    def ask(host: str) -> None:
        for i in range(5):
            client.get(f"https://{host}/{i}")

    started = time.monotonic()
    threads = [threading.Thread(target=ask, args=(h,)) for h in ("a.example", "b.example")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    elapsed = time.monotonic() - started
    # 5 requests per host at 100 ms: about 0.4 s side by side; one after the other would be about 0.9 s.
    assert elapsed < 0.75
    for host in ("a.example", "b.example"):
        stamps = times[host]
        assert min(b - a for a, b in itertools.pairwise(stamps)) >= 0.095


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
