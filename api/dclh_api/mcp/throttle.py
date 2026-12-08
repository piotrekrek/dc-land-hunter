"""Per-IP limits on the connector's open OAuth endpoints (security audit 08.12.2026, S6).

Anyone may call `/register` and `/authorize`: Claude registers itself, so they cannot need a login. Without a
limit one client could fill the client cap (new Claude connections refused) or write `oauth_requests` rows
without end. The team connects Claude a few times a month, so the limits are far above real use.

A plain ASGI middleware, not `BaseHTTPMiddleware`: it must not wrap the streamed MCP responses. The client
address is the one uvicorn resolved from Caddy's `X-Forwarded-For` (only Caddy is trusted, see compose).
"""

from __future__ import annotations

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from dclh_api.security import LoginThrottle

# LoginThrottle counts "failures"; here every request counts.
THROTTLES: dict[str, LoginThrottle] = {
    "/register": LoginThrottle(max_failures=20, window_s=3600.0),
    "/authorize": LoginThrottle(max_failures=60, window_s=600.0),
}


class OAuthThrottleMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        throttle = THROTTLES.get(scope["path"]) if scope["type"] == "http" else None
        if throttle is not None:
            client = scope.get("client")
            host = client[0] if client else "unknown"
            if throttle.blocked(host):
                response = JSONResponse(
                    {
                        "error": "temporarily_unavailable",
                        "error_description": "Too many requests from this address. Try again later.",
                    },
                    status_code=429,
                    headers={"Retry-After": str(int(throttle.window_s))},
                )
                await response(scope, receive, send)
                return
            throttle.record_failure(host)
        await self.app(scope, receive, send)
