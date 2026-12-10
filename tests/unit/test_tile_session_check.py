"""Caddy's session check for map tiles (GET /api/auth/check) and its in-memory cache. No database needed.

Every tile used to ask GET /api/auth/me, which looked the session up in the database; panning the map used up
the API's 15 connections and the whole API stalled (10.12.2026).
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from dclh_api.deps import db_session
from dclh_api.main import create_app
from dclh_api.routers import auth as auth_router
from dclh_api.security import SessionCheckCache, tile_session_cache
from dclh_pipeline.settings import REPO_ROOT

VALID = "valid-token"


def test_cache_hits_until_the_ttl_ends() -> None:
    now = [0.0]
    cache = SessionCheckCache(ttl_s=60, clock=lambda: now[0])
    assert not cache.hit(VALID)
    cache.add(VALID)
    assert cache.hit(VALID) and not cache.hit("other")
    now[0] = 59.9
    assert cache.hit(VALID)
    now[0] = 60
    assert not cache.hit(VALID)


def test_cache_keeps_hashes_not_tokens_and_discard_forgets() -> None:
    cache = SessionCheckCache()
    cache.add(VALID)
    assert VALID not in cache._valid_until and all(len(k) == 64 for k in cache._valid_until)
    cache.discard(VALID)
    cache.discard("never-added")
    assert not cache.hit(VALID)


def test_cache_stays_bounded() -> None:
    now = [0.0]
    cache = SessionCheckCache(ttl_s=10, max_size=3, clock=lambda: now[0])
    for t in ("a", "b", "c"):
        cache.add(t)
    now[0] = 11  # a, b, c expired: the next add drops them
    cache.add("d")
    assert len(cache._valid_until) == 1 and cache.hit("d")
    for t in ("e", "f"):
        cache.add(t)
    cache.add("g")  # full of live entries: start over rather than grow
    assert len(cache._valid_until) == 1 and cache.hit("g")


@pytest.fixture
def lookups(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """Each database session lookup the check makes; only VALID has a session."""
    calls: list[Any] = []

    def fake_user_for_token(_session: Any, token: str | None) -> Any:
        calls.append(token)
        return SimpleNamespace(email="ala@example.org") if token == VALID else None

    monkeypatch.setattr(auth_router, "user_for_token", fake_user_for_token)
    monkeypatch.setattr(auth_router, "delete_session", lambda *_args: None)
    tile_session_cache._valid_until.clear()
    return calls


@pytest.fixture
def client() -> TestClient:
    app = create_app()
    app.dependency_overrides[db_session] = lambda: MagicMock()
    return TestClient(app)


def test_a_valid_session_is_looked_up_once_for_many_tiles(client: TestClient, lookups: list[Any]) -> None:
    client.cookies.set("dclh_session", VALID)
    for _ in range(50):
        assert client.get("/api/auth/check").status_code == 204
    assert lookups == [VALID]


def test_no_cookie_or_a_bad_one_is_refused_every_time(client: TestClient, lookups: list[Any]) -> None:
    assert client.get("/api/auth/check").status_code == 401
    client.cookies.set("dclh_session", "forged")
    assert client.get("/api/auth/check").status_code == 401
    assert client.get("/api/auth/check").status_code == 401
    assert lookups == ["forged", "forged"]  # a refusal is never cached


def test_logout_ends_tile_access_at_once(client: TestClient, lookups: list[Any]) -> None:
    client.cookies.set("dclh_session", VALID)
    assert client.get("/api/auth/check").status_code == 204
    assert client.post("/api/auth/logout").status_code == 204
    assert not tile_session_cache.hit(VALID)


def test_caddy_checks_tiles_with_the_cached_endpoint() -> None:
    caddyfile = (REPO_ROOT / "infra" / "Caddyfile").read_text()
    assert caddyfile.count("uri /api/auth/check") == 2  # /tiles/* and /basemap/*
    assert "uri /api/auth/me" not in caddyfile
