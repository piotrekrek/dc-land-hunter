"""Session cookie, current-user dependencies and login throttling."""

from __future__ import annotations

import hashlib
import time
from collections import deque
from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from dclh_api.deps import db_session
from dclh_pipeline.auth import user_for_token
from dclh_pipeline.db.models import UserRow

COOKIE_NAME = "dclh_session"


def get_token(request: Request) -> str | None:
    return request.cookies.get(COOKIE_NAME)


def current_user(
    session: Annotated[Session, Depends(db_session)],
    token: Annotated[str | None, Depends(get_token)],
) -> UserRow:
    user = user_for_token(session, token)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wymagane logowanie")
    return user


def admin_user(user: Annotated[UserRow, Depends(current_user)]) -> UserRow:
    if user.role != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Wymagane uprawnienia administratora")
    return user


class LoginThrottle:
    """Blocks an (email, client) pair after too many failures. In memory: fine for one API process."""

    def __init__(
        self,
        max_failures: int = 5,
        window_s: float = 900.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.max_failures = max_failures
        self.window_s = window_s
        self._clock = clock
        self._failures: dict[str, deque[float]] = {}

    def _recent(self, key: str) -> deque[float] | None:
        """Failures inside the window, or None. Expired entries are dropped so the dict stays bounded."""
        q = self._failures.get(key)
        if q is None:
            return None
        cutoff = self._clock() - self.window_s
        while q and q[0] < cutoff:
            q.popleft()
        if not q:
            del self._failures[key]
            return None
        return q

    def blocked(self, key: str) -> bool:
        q = self._recent(key)
        return q is not None and len(q) >= self.max_failures

    def record_failure(self, key: str) -> None:
        q = self._recent(key)
        if q is None:
            q = self._failures[key] = deque()
        q.append(self._clock())

    def reset(self, key: str) -> None:
        self._failures.pop(key, None)


class SessionCheckCache:
    """Session tokens that passed the check recently, so map tiles do not each ask the database.

    Caddy checks the session for every tile (`forward_auth`), and panning the map sends a hundred tiles a
    minute; each check held one of the API's 15 database connections, which ran out (10.12.2026). Only valid
    tokens are kept, as SHA-256 hashes, for `ttl_s`. Logout drops its token at once; a session ended
    elsewhere (expiry, password change from the CLI) still opens tiles for up to `ttl_s`. In memory: fine
    for one API process.
    """

    def __init__(
        self, ttl_s: float = 60.0, max_size: int = 1024, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self.ttl_s = ttl_s
        self.max_size = max_size
        self._clock = clock
        self._valid_until: dict[str, float] = {}

    @staticmethod
    def _key(token: str) -> str:
        return hashlib.sha256(token.encode()).hexdigest()

    def hit(self, token: str) -> bool:
        until = self._valid_until.get(self._key(token))
        return until is not None and self._clock() < until

    def add(self, token: str) -> None:
        now = self._clock()
        if len(self._valid_until) >= self.max_size:
            self._valid_until = {k: t for k, t in self._valid_until.items() if t > now}
            if len(self._valid_until) >= self.max_size:
                self._valid_until.clear()
        self._valid_until[self._key(token)] = now + self.ttl_s

    def discard(self, token: str) -> None:
        self._valid_until.pop(self._key(token), None)


tile_session_cache = SessionCheckCache()

# Per (email, client) block: 5 wrong passwords for one account stop further tries for 15 minutes.
login_throttle = LoginThrottle()
# Per client across all emails: stops password spraying from one address. Higher threshold, so a shared
# office IP is not locked out by one person's typos.
LOGIN_IP_MAX_FAILURES = 50
login_ip_throttle = LoginThrottle(max_failures=LOGIN_IP_MAX_FAILURES)
