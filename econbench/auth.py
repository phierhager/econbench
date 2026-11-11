"""Workspace logins and account-specific server-provider permissions."""

import base64
import asyncio
import binascii
import json
import os
from pathlib import Path
import secrets

from starlette.requests import Request
from starlette.responses import JSONResponse
from .login_security import LoginLimiter, PasswordVerifier, parse_hash, password_hash
from .site import is_public_request

login_limiter = LoginLimiter()
password_verifier = PasswordVerifier()
_DUMMY_HASH = password_hash("not-a-real-account")


def configured_users():
    """An explicitly configured but invalid account file must never open access."""
    path = os.getenv("ECONBENCH_USERS_FILE")
    if path is None:
        return None
    try:
        users = json.loads(Path(path).read_text())
        if not isinstance(users, dict) or not users:
            raise ValueError("Expected accounts")
        for username, account in users.items():
            if not username or ":" in username or not isinstance(account, dict):
                raise ValueError("Invalid account")
            if set(account) - {"password", "password_hash", "server_providers"}:
                raise ValueError("Unknown account setting")
            if ("password" in account) == ("password_hash" in account):
                raise ValueError("Missing password")
            if "password_hash" in account:
                parse_hash(account["password_hash"])
            elif not isinstance(account["password"], str) or not account["password"]:
                raise ValueError("Missing password")
            providers = account.get("server_providers", [])
            if not isinstance(providers, list) or any(
                not isinstance(p, str)
                or p not in ("openai", "anthropic", "gemini", "openai_compatible", "ollama")
                for p in providers
            ):
                raise ValueError("Invalid provider permissions")
        return users
    except (OSError, ValueError, TypeError, AttributeError):
        raise ValueError("Workspace accounts are not configured correctly.") from None


def auth_configuration_valid() -> bool:
    try:
        if configured_users() is not None:
            return True
    except ValueError:
        return False
    required = os.getenv("ECONBENCH_REQUIRE_AUTH", "").lower() in ("1", "true", "yes")
    password = os.getenv("ECONBENCH_PASSWORD", "")
    username = os.getenv("ECONBENCH_USERNAME", "econbench")
    return bool(username) and (bool(password) or not required)


class WorkspaceAuthMiddleware:
    """Gate UI, assets and API with the browser's standard HTTP Basic login."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or is_public_request(scope):
            await self.app(scope, receive, send)
            return
        try:
            users = configured_users()
            configured = users is not None or auth_configuration_valid()
        except ValueError:
            configured = False
        if not configured:
            response = JSONResponse(
                {"detail": "Workspace authentication is not configured."},
                status_code=503,
                headers={"Cache-Control": "no-store"},
            )
            await response(scope, receive, send)
            return
        expected_password = os.getenv("ECONBENCH_PASSWORD", "")
        if users is None and not expected_password:
            await self.app(scope, receive, send)
            return
        expected_username = os.getenv("ECONBENCH_USERNAME", "econbench")
        authorization = Request(scope).headers.get("authorization", "")
        scheme, separator, encoded = authorization.partition(" ")
        valid = False
        username, password, colon = "", "", ""
        account = {}
        if len(authorization) > 16384:
            separator = ""
        if separator and scheme.lower() == "basic":
            try:
                decoded = base64.b64decode(encoded, validate=True).decode("utf-8")
                username, colon, password = decoded.partition(":")
            except (ValueError, UnicodeError, binascii.Error):
                pass
        stored_hash = ""
        if users is not None:
            account = users.get(username, {})
            expected_username = username if account else ""
            expected_password = account.get("password", "")
            stored_hash = account.get("password_hash", "")
        cache_key = stored_hash or f"plain:{expected_username}:{expected_password}"
        cached = bool(
            (stored_hash or expected_password)
            and password_verifier.cached(password, cache_key)
        )
        if not cached:
            client = scope.get("client")
            retry = login_limiter.consume(client[0] if client else "unknown")
            if retry:
                response = JSONResponse(
                    {"detail": "Too many login attempts. Try again shortly."},
                    status_code=429,
                    headers={"Retry-After": str(retry), "Cache-Control": "no-store"},
                )
                await response(scope, receive, send)
                return
        if colon and username:
            try:
                user_ok = secrets.compare_digest(
                    username.encode("utf-8"), expected_username.encode("utf-8")
                )
                if stored_hash or (users is not None and not account):
                    password_ok = cached or await asyncio.to_thread(
                        password_verifier.verify, password, stored_hash or _DUMMY_HASH
                    )
                else:
                    password_ok = secrets.compare_digest(
                        password.encode("utf-8"), expected_password.encode("utf-8")
                    )
                valid = (
                    bool(expected_password or stored_hash)
                    and user_ok and password_ok
                )
            except (ValueError, UnicodeError):
                valid = False
        if valid and not cached and not stored_hash:
            password_verifier.remember(password, cache_key)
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
        if users is not None:
            state = scope.setdefault("state", {})
            state["username"] = username
            state["server_providers"] = users[username].get("server_providers", [])
        await self.app(scope, receive, send)
