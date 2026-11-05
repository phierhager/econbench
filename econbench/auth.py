"""Optional shared-workspace login for deployments behind HTTPS.

The default loopback development service stays open. Hosted deployments can
require a server-side password; missing required configuration fails closed.
This is a shared workspace gate, not per-user identity or data isolation.
"""

import base64
import binascii
import os
import secrets

from starlette.requests import Request
from starlette.responses import JSONResponse


def auth_configuration_valid() -> bool:
    required = os.getenv("ECONBENCH_REQUIRE_AUTH", "").lower() in ("1", "true", "yes")
    password = os.getenv("ECONBENCH_PASSWORD", "")
    username = os.getenv("ECONBENCH_USERNAME", "econbench")
    return bool(username) and (bool(password) or not required)


class WorkspaceAuthMiddleware:
    """Gate UI, assets and API with the browser's standard HTTP Basic login."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("path") == "/healthz":
            await self.app(scope, receive, send)
            return
        if not auth_configuration_valid():
            response = JSONResponse(
                {"detail": "Workspace authentication is not configured."},
                status_code=503,
                headers={"Cache-Control": "no-store"},
            )
            await response(scope, receive, send)
            return
        expected_password = os.getenv("ECONBENCH_PASSWORD", "")
        if not expected_password:
            await self.app(scope, receive, send)
            return
        expected_username = os.getenv("ECONBENCH_USERNAME", "econbench")
        authorization = Request(scope).headers.get("authorization", "")
        scheme, separator, encoded = authorization.partition(" ")
        valid = False
        if separator and scheme.lower() == "basic":
            try:
                decoded = base64.b64decode(encoded, validate=True).decode("utf-8")
                username, colon, password = decoded.partition(":")
                user_ok = secrets.compare_digest(
                    username.encode("utf-8"), expected_username.encode("utf-8")
                )
                password_ok = secrets.compare_digest(
                    password.encode("utf-8"), expected_password.encode("utf-8")
                )
                valid = bool(colon) and user_ok and password_ok
            except (ValueError, UnicodeError, binascii.Error):
                valid = False
        if not valid:
            response = JSONResponse(
                {"detail": "Authentication required."},
                status_code=401,
                headers={
                    "WWW-Authenticate": 'Basic realm="EconBench", charset="UTF-8"',
                    "Cache-Control": "no-store",
                },
            )
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)
