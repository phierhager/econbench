"""Restrict the desktop program's loopback server to its own window.

Any local process or web page can reach a loopback port, so the port alone is
no protection. The guard requires:

* the exact ``127.0.0.1:<port>`` Host header, which defeats DNS rebinding from
  malicious websites;
* a single-use launch token, known only to the program, which exchanges for
* an HttpOnly, SameSite=Strict session cookie that must accompany every request.
  Each exchange issues a new session, so earlier cookies stop working.
"""

from __future__ import annotations

import secrets
import threading
from urllib.parse import parse_qs

from starlette.responses import JSONResponse, RedirectResponse

BOOTSTRAP_PATH = "/__desktop/session"
COOKIE = "econbench_desktop"
UNGUARDED = frozenset({"/healthz"})
DESKTOP_IDENTITY = "desktop"


class DesktopGuard:
    def __init__(self, app, *, port: int, launch_token: str, home: str = "/app/"):
        self.app = app
        self.allowed_host = f"127.0.0.1:{port}".encode()
        self.home = home
        self.session = secrets.token_urlsafe(32)
        self._launch_token = launch_token
        self._lock = threading.Lock()

    def bootstrap_url(self) -> str:
        return f"http://{self.allowed_host.decode()}{BOOTSTRAP_PATH}?token={self._launch_token}"

    def new_launch_url(self) -> str:
        """Issue a fresh single-use link, invalidating any unused previous one."""
        with self._lock:
            self._launch_token = secrets.token_urlsafe(32)
        return self.bootstrap_url()

    def _consume(self, token: str) -> str | None:
        """Exchange the launch token for a fresh session; None if invalid."""
        with self._lock:
            expected = self._launch_token
            if not expected or not secrets.compare_digest(token.encode(), expected.encode()):
                return None
            # Single use, and every launch rotates the session.
            self._launch_token = ""
            self.session = secrets.token_urlsafe(32)
            return self.session

    def _authorised(self, scope) -> bool:
        for key, value in scope.get("headers", []):
            if key == b"cookie":
                for part in value.decode("latin-1").split(";"):
                    name, _, token = part.strip().partition("=")
                    if name == COOKIE and secrets.compare_digest(
                        token.encode(), self.session.encode()
                    ):
                        return True
        return False

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            await self.app(scope, receive, send)
            return
        if scope["type"] != "http":
            return  # No websockets are offered; closing the scope rejects them.
        hosts = [v for k, v in scope.get("headers", []) if k == b"host"]
        if hosts != [self.allowed_host]:
            await _deny(scope, receive, send, 421, "Unexpected host.")
            return
        path = scope.get("path", "")
        if path in UNGUARDED:
            await self.app(scope, receive, send)
            return
        if path == BOOTSTRAP_PATH:
            query = parse_qs(scope.get("query_string", b"").decode("latin-1"))
            token = (query.get("token") or [""])[0]
            session = self._consume(token) if scope.get("method") == "GET" else None
            if session is None:
                await _deny(scope, receive, send, 403, "This launch link was already used. Restart EconBench.")
                return
            response = RedirectResponse(self.home, status_code=303)
            response.set_cookie(COOKIE, session, httponly=True, samesite="strict", path="/")
            response.headers["Cache-Control"] = "no-store"
            await response(scope, receive, send)
            return
        if not self._authorised(scope):
            await _deny(scope, receive, send, 403, "Open EconBench from its program window.")
            return
        if path == "/":
            # The public landing page and its external links are for websites,
            # not the program window.
            await RedirectResponse(self.home, status_code=303)(scope, receive, send)
            return
        state = scope.setdefault("state", {})
        state["fixed_identity"] = DESKTOP_IDENTITY
        await self.app(scope, receive, send)


async def _deny(scope, receive, send, status, message):
    response = JSONResponse({"detail": message}, status_code=status, headers={"Cache-Control": "no-store"})
    await response(scope, receive, send)
