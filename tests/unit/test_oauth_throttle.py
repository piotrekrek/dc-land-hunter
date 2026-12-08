"""Per-IP limits on the open OAuth endpoints (security audit 08.12.2026, S6)."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import PlainTextResponse
from starlette.routing import Route
from starlette.testclient import TestClient

from dclh_api.mcp import throttle
from dclh_api.mcp.throttle import OAuthThrottleMiddleware
from dclh_api.security import LoginThrottle


def _ok(_request: Request) -> PlainTextResponse:
    return PlainTextResponse("ok")


APP = Starlette(
    routes=[
        Route(p, _ok, methods=["GET", "POST"]) for p in ("/register", "/authorize", "/mcp", "/api/health")
    ]
)
APP.add_middleware(OAuthThrottleMiddleware)


@pytest.fixture(autouse=True)
def small_limits(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setattr(
        throttle,
        "THROTTLES",
        {"/register": LoginThrottle(max_failures=3), "/authorize": LoginThrottle(max_failures=3)},
    )
    yield


def client(host: str) -> TestClient:
    return TestClient(APP, client=(host, 50000))


@pytest.mark.parametrize("path", ["/register", "/authorize"])
def test_the_request_over_the_limit_is_429(path: str) -> None:
    c = client("203.0.113.1")
    assert [c.post(path).status_code for _ in range(3)] == [200, 200, 200]
    refused = c.post(path)
    assert refused.status_code == 429
    assert refused.json()["error"] == "temporarily_unavailable"
    assert int(refused.headers["Retry-After"]) > 0


def test_another_address_is_not_held_up() -> None:
    for _ in range(4):
        client("203.0.113.1").post("/register")
    assert client("203.0.113.2").post("/register").status_code == 200


def test_the_endpoints_count_separately() -> None:
    c = client("203.0.113.1")
    for _ in range(4):
        c.post("/register")
    assert c.get("/authorize").status_code == 200


@pytest.mark.parametrize("path", ["/mcp", "/api/health"])
def test_other_paths_have_no_limit(path: str) -> None:
    c = client("203.0.113.1")
    assert all(c.post(path).status_code == 200 for _ in range(10))
