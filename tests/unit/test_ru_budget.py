"""One slow RU service must not eat the night window: a budget on RU requests, and what happens when it runs out."""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from dclh_pipeline import layers
from dclh_pipeline.http import PoliteClient
from dclh_pipeline.response_cache import ResponseCache
from dclh_pipeline.snapshots import SnapshotStore
from dclh_pipeline.sources.ru import (
    RuBudget,
    RuBudgetExhaustedError,
    RuMpzpConnector,
    RuPlanOgolnyConnector,
    RuServiceError,
    tiles,
)

from .test_layers import BBOX as LAYERS_BBOX
from .test_layers import POWIAT, FakeStore, Recorder, patched  # noqa: F401
from .test_ru import BBOX, SPEC, page, sp_zone

ClientFactory = Callable[..., PoliteClient]


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def gateway_timeout(
    seen: list[httpx.Request], clock: Clock | None = None, took_s: float = 0.0
) -> Callable[[httpx.Request], httpx.Response]:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        seen.append(request)
        if clock is not None:
            clock.now += took_s
        return httpx.Response(504, content=b"Gateway Timeout")

    return handler


# ----------------------------------------------------------------------------- the budget itself


def test_the_budget_runs_out_by_time_and_stays_out() -> None:
    clock = Clock()
    budget = RuBudget(100, 15, clock=clock)
    budget.check()
    clock.now = 99.9
    budget.check()
    clock.now = 100.0
    with pytest.raises(RuBudgetExhaustedError, match="time budget"):
        budget.check()
    clock.now = 0.0  # even a clock that went back does not reopen it
    with pytest.raises(RuBudgetExhaustedError):
        budget.check()
    assert budget.exhausted


def test_failures_in_a_row_exhaust_it_but_an_answer_in_between_resets_the_count() -> None:
    budget = RuBudget(1e9, 3, clock=Clock())
    for _ in range(2):
        budget.record(ok=False)
    budget.record(ok=True)
    for _ in range(2):
        budget.record(ok=False)
    budget.check()  # 2 in a row: still open
    budget.record(ok=False)
    with pytest.raises(RuBudgetExhaustedError, match="3 requests in a row"):
        budget.check()
    assert budget.report()["failures"] == 5 and budget.report()["requests"] == 6


def test_a_zero_budget_sends_no_request_at_all(tmp_path: Path, make_client: ClientFactory) -> None:
    seen: list[httpx.Request] = []
    connector = RuMpzpConnector(SPEC, bbox=BBOX, budget=RuBudget(0, 15, clock=Clock()))
    with pytest.raises(RuBudgetExhaustedError):
        connector.fetch(make_client(gateway_timeout(seen), retries=0), SnapshotStore(tmp_path))
    assert seen == []


# ----------------------------------------------------------------------------- the connector


def test_a_service_answering_504_to_everything_is_given_up_after_n_failures(
    tmp_path: Path, make_client: ClientFactory
) -> None:
    seen: list[httpx.Request] = []
    budget = RuBudget(1e9, 5, clock=Clock())
    store = SnapshotStore(tmp_path)
    with pytest.raises(RuBudgetExhaustedError):
        RuMpzpConnector(SPEC, bbox=BBOX, budget=budget).fetch(
            make_client(gateway_timeout(seen), retries=0), store
        )
    assert len(seen) == 5  # not the ~60 requests the skip limit would have allowed
    assert store.latest("ru") is None  # nothing half-written is kept as a snapshot


def test_a_slow_service_is_given_up_after_the_time_budget(tmp_path: Path, make_client: ClientFactory) -> None:
    clock = Clock()
    seen: list[httpx.Request] = []
    budget = RuBudget(600, 1_000, clock=clock)  # many failures allowed: only the time counts
    with pytest.raises(RuBudgetExhaustedError, match="time budget"):
        RuMpzpConnector(SPEC, bbox=BBOX, budget=budget).fetch(
            make_client(gateway_timeout(seen, clock, took_s=120), retries=0), SnapshotStore(tmp_path)
        )
    assert len(seen) == 5  # 5 x 120 s = 600 s


def test_a_dropped_connection_counts_as_a_failure_too(tmp_path: Path, make_client: ClientFactory) -> None:
    seen: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        seen.append(1)
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(RuBudgetExhaustedError):
        RuMpzpConnector(SPEC, bbox=BBOX, budget=RuBudget(1e9, 4, clock=Clock())).fetch(
            make_client(handler, retries=0), SnapshotStore(tmp_path)
        )
    assert len(seen) == 4


def test_a_refused_feature_is_not_an_outage(tmp_path: Path, make_client: ClientFactory) -> None:
    """400 "Invalid request" is one broken feature, not a sick service: it does not count against the budget."""
    zones = [sp_zone(i, 621_000 + 600 * i, 471_000, 500) for i in range(3)]

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        start, count = int(request.url.params["startIndex"]), int(request.url.params["count"])
        if (start, count) == (0, 10):
            return httpx.Response(400, content=b"Invalid request")
        if start < 3:
            return httpx.Response(200, content=page([zones[start]], 3))
        return httpx.Response(200, content=page([], 3))

    budget = RuBudget(1e9, 2, clock=Clock())
    connector = RuPlanOgolnyConnector(SPEC, bbox=BBOX, budget=budget)
    snapshot = connector.fetch(make_client(handler, retries=0), SnapshotStore(tmp_path))
    assert len(connector.parse(snapshot)) == 3
    assert not budget.exhausted and budget.failures == 0


def test_a_healthy_service_leaves_the_budget_alone_and_counts_the_tiles(
    tmp_path: Path, make_client: ClientFactory
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(200, content=page([], 0))

    budget = RuBudget(1e9, 15, clock=Clock())
    budget.tiles_total = len(tiles(BBOX))
    RuMpzpConnector(SPEC, bbox=BBOX, budget=budget).fetch(make_client(handler), SnapshotStore(tmp_path))
    report = budget.report()
    assert report["exhausted"] is False and report["tiles_fetched"] == 1 and report["tiles_skipped"] == 0


def test_answered_pages_stay_in_the_response_cache_for_the_next_run(
    tmp_path: Path, make_client: ClientFactory
) -> None:
    """What was fetched is kept: the next run asks only for what is still missing."""
    zones = [sp_zone(i, 621_000 + 600 * i, 471_000, 500) for i in range(12)]
    calls: list[tuple[int, int]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        key = (int(request.url.params["startIndex"]), int(request.url.params["count"]))
        calls.append(key)
        if key == (0, 10):
            return httpx.Response(200, content=page(zones[:10], 12))
        return httpx.Response(504, content=b"Gateway Timeout")

    cache = ResponseCache(tmp_path / "cache", timedelta(days=1))
    for _ in range(2):
        calls.clear()
        with pytest.raises(RuBudgetExhaustedError):
            RuPlanOgolnyConnector(SPEC, bbox=BBOX, budget=RuBudget(1e9, 3, clock=Clock())).fetch(
                make_client(handler, retries=0, cache=cache), SnapshotStore(tmp_path / "raw")
            )
    assert (0, 10) not in calls  # the second run took the first page from the cache


# ----------------------------------------------------------------------------- the layers


def test_ru_zoning_layers_counts_skipped_tiles_when_the_budget_runs_out(
    tmp_path: Path, make_client: ClientFactory
) -> None:
    seen: list[httpx.Request] = []
    budget = RuBudget(1e9, 4, clock=Clock())
    config: Any = SimpleNamespace(get=lambda name: SPEC)
    with pytest.raises(RuBudgetExhaustedError):
        layers.ru_zoning_layers(
            config,
            make_client(gateway_timeout(seen), retries=0),
            SnapshotStore(tmp_path),
            BBOX,
            budget=budget,
        )
    report = budget.report()
    assert report["exhausted"] is True
    assert report["tiles_fetched"] == 0 and report["tiles_skipped"] == 4 * len(tiles(BBOX))
    assert report["failures"] == 4


def _area(ru: Callable[..., Any], budget: RuBudget) -> tuple[layers.AreaLayers, Recorder]:
    recorder = Recorder()
    config: Any = SimpleNamespace(get=lambda name: name)
    area = layers.load_area_layers(
        object(),  # type: ignore[arg-type]
        config,
        FakeStore(),  # type: ignore[arg-type]
        LAYERS_BBOX,
        "1421",
        powiat_area=POWIAT,
        reporter=recorder,
        strict=True,
        ru_budget=budget,
    )
    return area, recorder


def test_a_search_goes_on_without_zoning_when_the_ru_budget_runs_out(patched: pytest.MonkeyPatch) -> None:  # noqa: F811
    def out_of_budget(*args: object, **kwargs: object) -> None:
        raise RuBudgetExhaustedError("RU: time budget of 2100 s used up")

    patched.setattr(layers, "ru_zoning_layers", out_of_budget)
    area, recorder = _area(out_of_budget, RuBudget(1, 1))
    assert area.zoning == () and area.plan_ogolny is None  # unknown, as for a place with no plan
    assert area.flood is not None and area.housing is not None  # the other layers are untouched
    assert ("finish", "zoning", True) in recorder.events


def test_a_service_error_leaves_ru_out_and_says_why(patched: pytest.MonkeyPatch) -> None:  # noqa: F811
    # 12.12.2026: three powiat searches failed on one refused RU tile each.
    def refused(*args: object, **kwargs: object) -> None:
        raise RuServiceError("RU: the server refused 10 features of app-mpzp:AktPlanowaniaPrzestrzennego")

    patched.setattr(layers, "ru_zoning_layers", refused)
    budget = RuBudget(1e9, 15)
    area, recorder = _area(refused, budget)
    assert area.zoning == () and area.plan_ogolny is None
    assert area.flood is not None and area.housing is not None
    assert ("finish", "zoning", True) in recorder.events
    report = budget.report()
    assert report["exhausted"] is True
    assert "service error" in str(report["reason"]) and "refused 10 features" in str(report["reason"])


def test_a_budget_reason_is_not_overwritten_by_a_later_give_up() -> None:
    budget = RuBudget(0, 15)
    with pytest.raises(RuBudgetExhaustedError):
        budget.check()
    budget.give_up("service error: whatever")
    assert budget.reason is not None and "time budget" in budget.reason


def test_a_service_error_without_a_budget_also_leaves_ru_out(patched: pytest.MonkeyPatch) -> None:  # noqa: F811
    def refused(*args: object, **kwargs: object) -> None:
        raise RuServiceError("RU: got 3 of 9 features; the response is incomplete")

    patched.setattr(layers, "ru_zoning_layers", refused)
    recorder = Recorder()
    config: Any = SimpleNamespace(get=lambda name: name)
    area = layers.load_area_layers(
        object(),  # type: ignore[arg-type]
        config,
        FakeStore(),  # type: ignore[arg-type]
        LAYERS_BBOX,
        "1421",
        powiat_area=POWIAT,
        reporter=recorder,
        strict=True,
    )
    assert area.zoning == () and area.plan_ogolny is None


def test_an_error_in_our_own_code_still_fails_a_search(patched: pytest.MonkeyPatch) -> None:  # noqa: F811
    def broken(*args: object, **kwargs: object) -> None:
        raise ValueError("RU app-mpzp: fields ['status_href'] not found")

    patched.setattr(layers, "ru_zoning_layers", broken)
    with pytest.raises(ValueError, match="not found"):
        _area(broken, RuBudget(1e9, 15))
