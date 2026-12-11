"""End-to-end checks run inside the shipped program (``--self-test``).

CI runs them against the extracted release archive on each operating system,
so they exercise the exact files users download: bundled Python, the engine,
the web interface and the desktop security guard, over real HTTP.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from http.cookiejar import CookieJar
import json
import time
from typing import Callable
import urllib.error
import urllib.request

from .. import __version__


@dataclass
class CheckResult:
    name: str
    ok: bool
    detail: str
    seconds: float


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class HttpClient:
    """Stdlib client: no proxies (loopback must never leave the machine)."""

    def __init__(self, base: str):
        self.base = base
        self.cookies = CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            urllib.request.HTTPCookieProcessor(self.cookies),
            _NoRedirect(),
        )

    def request(self, path, *, method="GET", body=None, headers=None, cookies=True):
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(self.base + path, data=data, method=method)
        for key, value in (headers or {}).items():
            request.add_unredirected_header(key, value)
        if data is not None:
            request.add_header("Content-Type", "application/json")
        opener = self.opener if cookies else urllib.request.build_opener(
            urllib.request.ProxyHandler({}), _NoRedirect()
        )
        try:
            with opener.open(request, timeout=30) as response:
                return response.status, response.headers, response.read()
        except urllib.error.HTTPError as error:
            return error.code, error.headers, error.read()


class CheckFailed(AssertionError):
    pass


def expect(condition, message):
    if not condition:
        raise CheckFailed(message)


def headless_checks(base: str, bootstrap_url: str) -> list[tuple[str, Callable[[], str]]]:
    client = HttpClient(base)
    path_of = bootstrap_url[len(base):]
    origin = {"Origin": base}

    def health():
        status, _, body = client.request("/healthz")
        expect(status == 200 and json.loads(body)["status"] == "ok", f"healthz {status}")
        return "server healthy"

    def foreign_host_rejected():
        status, _, _ = client.request("/app/", headers={"Host": "attacker.example"})
        expect(status == 421, f"foreign Host returned {status}")
        return "DNS-rebinding Host rejected"

    def unauthenticated_rejected():
        for path in ("/app/", "/api/status", "/api/experiments", "/static/app.js"):
            status, _, _ = client.request(path, cookies=False)
            expect(status == 403, f"{path} without session returned {status}")
        return "requests without a session are refused"

    def wrong_token_rejected():
        status, _, _ = client.request(path_of.split("=")[0] + "=wrong", cookies=False)
        expect(status == 403, f"wrong launch token returned {status}")
        return "invalid launch token refused"

    def session_bootstrap():
        status, headers, _ = client.request(path_of)
        expect(status == 303 and headers["Location"] == "/app/", f"bootstrap returned {status}")
        cookie = headers.get("Set-Cookie", "")
        expect("HttpOnly" in cookie and "SameSite=strict" in cookie.replace("Strict", "strict"), "cookie flags")
        replay, _, _ = client.request(path_of, cookies=False)
        expect(replay == 403, f"replayed launch token returned {replay}")
        return "single-use launch token exchanged for HttpOnly session"

    def workspace_assets():
        status, headers, body = client.request("/app/")
        expect(status == 200 and b'<div id="app">' in body, f"/app/ returned {status}")
        expect("frame-ancestors 'none'" in headers.get("Content-Security-Policy", ""), "CSP missing")
        for asset in ("/static/app.js", "/static/styles.css", "/favicon.ico"):
            code, _, content = client.request(asset)
            expect(code == 200 and content, f"{asset} returned {code}")
        return "interface and assets served with security headers"

    def api_status():
        status, _, body = client.request("/api/status")
        data = json.loads(body)
        expect(status == 200 and data["version"] == __version__, f"status {status}")
        return f"API version {data['version']}"

    def cross_origin_write_rejected():
        status, _, _ = client.request(
            "/api/experiments", method="POST", body={}, headers={"Origin": "http://attacker.example"}
        )
        expect(status == 403, f"cross-origin write returned {status}")
        return "cross-origin writes refused"

    def experiment_round_trip():
        from ..schema import ExperimentConfig

        config = ExperimentConfig(name="Desktop self-test", periods=20, seeds=[1, 2]).model_dump()
        status, _, body = client.request("/api/experiments", method="POST", body=config, headers=origin)
        expect(status == 202, f"create returned {status}: {body[:200]!r}")
        job_id = json.loads(body)["id"]
        deadline = time.monotonic() + 120
        while True:
            _, _, body = client.request(f"/api/experiments/{job_id}")
            job = json.loads(body)
            if job["status"] not in ("queued", "running", "cancelling"):
                break
            expect(time.monotonic() < deadline, "experiment did not finish in time")
            time.sleep(0.05)
        expect(job["status"] == "completed", f"experiment {job['status']}: {job.get('error')}")
        status, _, body = client.request(f"/api/experiments/{job_id}/export?format=json")
        result = json.loads(body)
        expect(status == 200 and len(result["runs"]) == 2, "JSON export incomplete")
        digest = result.get("provenance", {}).get("implementation_sha256")
        expect(digest and len(digest) == 64, "scientific implementation fingerprint missing")
        status, _, body = client.request(f"/api/experiments/{job_id}/export?format=csv")
        rows = body.decode().strip().splitlines()
        expect(status == 200 and len(rows) == 1 + 2 * 20 * 2, f"CSV export has {len(rows)} lines")
        status, _, body = client.request(f"/api/experiments/{job_id}/export?format=report")
        expect(status == 200 and b"95% Student t" in body, "report export incomplete")
        status, _, body = client.request("/api/experiments")
        expect(any(item["id"] == job_id for item in json.loads(body)), "experiment not listed")
        return "baseline experiment ran, persisted and exported as JSON, CSV and report"

    return [
        ("health", health),
        ("foreign_host_rejected", foreign_host_rejected),
        ("unauthenticated_rejected", unauthenticated_rejected),
        ("wrong_token_rejected", wrong_token_rejected),
        ("session_bootstrap", session_bootstrap),
        ("workspace_assets", workspace_assets),
        ("api_status", api_status),
        ("cross_origin_write_rejected", cross_origin_write_rejected),
        ("experiment_round_trip", experiment_round_trip),
    ]


def run_checks(checks) -> list[CheckResult]:
    results = []
    for name, check in checks:
        started = time.monotonic()
        try:
            detail, ok = check(), True
        except Exception as exc:  # Every failure is reported, never raised.
            detail, ok = f"{type(exc).__name__}: {exc}", False
        results.append(CheckResult(name, ok, detail, round(time.monotonic() - started, 3)))
    return results


def window_check(window, timeout: float = 90.0) -> CheckResult:
    """Wait until the web view has rendered the workspace, then close it."""
    started = time.monotonic()
    script = "(() => { const a = document.querySelector('#app'); return a ? a.childElementCount : -1; })()"
    detail, ok = "workspace did not render in the native window", False
    try:
        # Wait for the launch redirect to finish before sending code to the page.
        if not window.events.loaded.wait(timeout):
            return CheckResult("native_window", False, detail, round(time.monotonic() - started, 3))
        while time.monotonic() - started < timeout:
            try:
                # evaluate_js uses eval(), which the workspace CSP disallows.
                count = int(window.run_js(script))
            except Exception:
                count = None
            if count is not None and count > 0:
                detail, ok = "native window rendered the workspace", True
                break
            time.sleep(0.5)
    finally:
        window.destroy()
    return CheckResult("native_window", ok, detail, round(time.monotonic() - started, 3))


def report(results: list[CheckResult]) -> dict:
    return {
        "version": __version__,
        "passed": all(r.ok for r in results) and bool(results),
        "checks": [asdict(r) for r in results],
    }
