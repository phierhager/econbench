"""Short-lived personal API keys; no database, browser storage or environment mutation."""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import ipaddress
import os
import re
import secrets
import threading
import time
from collections.abc import Mapping
from typing import Literal

from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict, SecretStr, field_validator

from .site import is_public_request

PERSONAL_PROVIDERS = ("openai", "anthropic", "gemini")
KEY_VARIABLES = {
    "openai": "OPENAI_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "gemini": "GEMINI_API_KEY",
    "openai_compatible": "OPENAI_COMPATIBLE_API_KEY",
}
KEY_TTL_SECONDS = 3600


def environment_key(provider: str) -> str:
    value = os.getenv(KEY_VARIABLES.get(provider, ""), "")
    if provider == "gemini" and not value:
        value = os.getenv("GOOGLE_API_KEY", "")
    return value


def server_keys_allowed(providers=None) -> bool:
    if providers is not None:
        return bool(providers)
    return os.getenv("ECONBENCH_ALLOW_SERVER_KEYS", "").lower() in ("1", "true", "yes")


def local_hostname(host: str | None) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host or "").is_loopback
    except ValueError:
        return False


def require_private_transport(request: Request):
    """Require HTTPS as established by the server's trusted proxy middleware.

    Origin and X-Forwarded-Proto headers alone cannot waive this requirement.
    Loopback is allowed for local development and SSH port forwarding.
    """
    if local_hostname(request.url.hostname) or request.url.scheme == "https":
        return
    raise HTTPException(
        403,
        "The server could not verify HTTPS. Ask its operator to configure the HTTPS gateway, or use a local SSH-forwarded address.",
    )


class BrowserSessionMiddleware:
    """Random host-only HttpOnly cookie identifies a browser's private workspace.

    Only its SHA256 digest is used by storage and the in-memory key registry.
    The cookie survives a server restart; keys do not. Clearing the cookie loses
    access to this browser's private records, so users should export evidence.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or is_public_request(scope):
            await self.app(scope, receive, send)
            return
        state = scope.setdefault("state", {})
        request = Request(scope)
        local = local_hostname(request.url.hostname)
        cookie_name = "econbench_session" if local else "__Host-econbench_session"
        # Single-user desktop programs: their guard already authenticated the
        # window, and records must survive restarts of its cookie store.
        fixed = state.get("fixed_identity")
        token = fixed or request.cookies.get(cookie_name, "")
        new = not fixed and not re.fullmatch(r"[A-Za-z0-9_-]{43}", token)
        if new:
            token = secrets.token_urlsafe(32)
        identity = token
        if "username" in state:
            identity = state["username"] + ":" + token
        state["owner"] = hashlib.sha256(identity.encode()).hexdigest()
        path = scope.get("path", "")
        set_cookie = not fixed and (new or path.startswith("/api/") or path == "/app/")

        async def with_cookie(message):
            if message["type"] == "http.response.start":
                from starlette.responses import Response

                headers = list(message.get("headers", []))
                if set_cookie:
                    response = Response()
                    response.set_cookie(
                        cookie_name,
                        token,
                        max_age=30 * 86400,
                        path="/",
                        httponly=True,
                        secure=not local,
                        samesite="strict",
                    )
                    headers.extend(
                        (k, v) for k, v in response.raw_headers if k == b"set-cookie"
                    )
                if path.startswith("/api/"):
                    headers = [
                        (k, v) for k, v in headers if k.lower() != b"cache-control"
                    ]
                    headers.append((b"cache-control", b"no-store"))
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, with_cookie)


class CredentialSubmission(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: Literal["openai", "anthropic", "gemini"]
    api_key: SecretStr

    @field_validator("api_key")
    @classmethod
    def valid_key(cls, value: SecretStr):
        key = value.get_secret_value()
        if not 8 <= len(key) <= 4096 or any(ord(c) < 33 or ord(c) > 126 for c in key):
            raise ValueError("Enter a valid developer API key without whitespace.")
        return value


@dataclass(repr=False)
class _Entry:
    value: str = field(repr=False)
    expires_at: float


class CredentialVault:
    """Bounded, thread-safe in-process storage; expiration applies to new jobs.

    A launched job gets an explicit runtime-only copy so expiration does not
    unexpectedly break a paid experiment. Forgetting a key cancels those jobs
    through the API; in-flight provider requests may still finish.
    """

    def __init__(self, ttl=KEY_TTL_SECONDS, clock=time.time, max_sessions=256):
        self.ttl, self.clock, self.max_sessions = ttl, clock, max_sessions
        self._entries: dict[str, dict[str, _Entry]] = {}
        self._lock = threading.RLock()

    def _prune(self):
        now = self.clock()
        for owner in list(self._entries):
            self._entries[owner] = {
                p: e for p, e in self._entries[owner].items() if e.expires_at > now
            }
            if not self._entries[owner]:
                del self._entries[owner]

    def clear(self):
        with self._lock:
            self._entries.clear()

    def prune(self):
        with self._lock:
            self._prune()

    def put(self, owner, provider, key):
        if provider not in PERSONAL_PROVIDERS:
            raise ValueError("Unsupported personal provider")
        with self._lock:
            self._prune()
            if owner not in self._entries and len(self._entries) >= self.max_sessions:
                raise HTTPException(
                    429,
                    "Personal-key capacity reached. Try again after an existing key expires.",
                )
            self._entries.setdefault(owner, {})[provider] = _Entry(
                key, self.clock() + self.ttl
            )

    def snapshot(self, owner) -> dict[str, str]:
        with self._lock:
            self._prune()
            return {p: e.value for p, e in self._entries.get(owner, {}).items()}

    def status(self, owner):
        with self._lock:
            self._prune()
            return {
                p: {"attached": True, "expires_at": e.expires_at}
                for p, e in self._entries.get(owner, {}).items()
            }

    def forget(self, owner, provider=None):
        with self._lock:
            if provider is None:
                self._entries.pop(owner, None)
            elif owner in self._entries:
                self._entries[owner].pop(provider, None)
                if not self._entries[owner]:
                    del self._entries[owner]


def redact(value, keys: Mapping[str, str]):
    """Remove known credentials from persisted copies, including echoed outputs."""
    if isinstance(value, str):
        for key in keys.values():
            if key:
                value = value.replace(key, "[API key redacted]")
        return value
    if isinstance(value, dict):
        return {redact(k, keys): redact(v, keys) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(v, keys) for v in value]
    return value
