"""Transport-level protections shared by the hosted site and desktop programs."""

from urllib.parse import urlsplit

from starlette.datastructures import MutableHeaders
from starlette.responses import JSONResponse

MUTATING_METHODS = ("POST", "PUT", "PATCH", "DELETE")

# The workspace renders charts with inline style attributes. Public pages need
# no inline styles, so they receive the strictest policy.
WORKSPACE_CSP = (
    "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self'; "
    "img-src 'self' data:; connect-src 'self'; font-src 'self'; object-src 'none'; "
    "base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)
PUBLIC_CSP = (
    "default-src 'none'; style-src 'self'; script-src 'self'; img-src 'self'; "
    "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)


def security_headers(*, https: bool, public: bool) -> dict[str, str]:
    headers = {
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "same-origin",
        "X-Frame-Options": "DENY",
        "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
        "Cross-Origin-Opener-Policy": "same-origin",
        "Cross-Origin-Resource-Policy": "same-origin",
        "Content-Security-Policy": PUBLIC_CSP if public else WORKSPACE_CSP,
    }
    if https:
        headers["Strict-Transport-Security"] = "max-age=31536000"
    return headers


class SecurityHeadersMiddleware:
    """Reject cross-origin writes and attach browser hardening headers.

    ``is_public`` selects the stricter policy for the public site; it is passed
    in so this module stays independent of the site's routing.
    """

    def __init__(self, app, is_public=lambda path: False, public_form_path=None):
        self.app, self.is_public = app, is_public
        self.public_form_path = public_form_path

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = dict(
            (k.decode("latin-1").lower(), v.decode("latin-1"))
            for k, v in scope.get("headers", [])
        )
        origin = headers.get("origin")
        if scope.get("method") in MUTATING_METHODS and origin is not None:
            try:
                origin_host = urlsplit(origin).netloc
            except ValueError:
                origin_host = None
            if not origin_host or origin_host != headers.get("host"):
                response = JSONResponse(
                    {"detail": "Cross-origin experiment mutations are disabled"},
                    status_code=403,
                )
                await self._send_with_headers(response, scope, receive, send)
                return
        await self._send_with_headers(self.app, scope, receive, send)

    async def _send_with_headers(self, app, scope, receive, send):
        extra = security_headers(
            https=scope.get("scheme") == "https",
            public=self.is_public(scope.get("path", "")),
        )
        if scope.get("path") == self.public_form_path:
            extra["Content-Security-Policy"] = PUBLIC_CSP.replace("form-action 'none'", "form-action 'self'")

        async def wrapped(message):
            if message["type"] == "http.response.start":
                response_headers = MutableHeaders(scope=message)
                for key, value in extra.items():
                    response_headers[key] = value
            await send(message)

        await app(scope, receive, wrapped)


class RequestBodyLimitMiddleware:
    """Bound incoming bodies, including requests without Content-Length."""

    def __init__(self, app, limit=2 * 1024 * 1024):
        self.app, self.limit = app, limit

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("method") not in MUTATING_METHODS:
            await self.app(scope, receive, send)
            return
        chunks, size = [], 0
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            size += len(chunk)
            if size > self.limit:
                response = JSONResponse(
                    {"detail": "Request body exceeds the 2 MiB limit."},
                    status_code=413,
                    headers={"Cache-Control": "no-store"},
                )
                await response(scope, receive, send)
                return
            chunks.append(chunk)
            if not message.get("more_body", False):
                break
        pending = True

        async def replay():
            nonlocal pending
            if pending:
                pending = False
                return {"type": "http.request", "body": b"".join(chunks), "more_body": False}
            return await receive()

        await self.app(scope, replay, send)
