"""Desktop program: loopback guard, data locations, single instance, self-test."""

import json
import os
from pathlib import Path
import subprocess
import sys
from threading import Event
from types import SimpleNamespace
from urllib.request import url2pathname
from urllib.parse import urlsplit

from fastapi.testclient import TestClient
import pytest

from econbench import api
from econbench.desktop import window
from econbench.desktop.guard import BOOTSTRAP_PATH, COOKIE, DesktopGuard
from econbench.desktop.instance import AlreadyRunning, SingleInstanceLock
from econbench.desktop.paths import user_data_dir
from econbench.desktop.window import configure_linux_sandbox, gui_backend

PORT = 43123
BASE = f"http://127.0.0.1:{PORT}"


@pytest.fixture
def guard(monkeypatch):
    for name in ("ECONBENCH_PASSWORD", "ECONBENCH_USERS_FILE", "ECONBENCH_REQUIRE_AUTH"):
        monkeypatch.delenv(name, raising=False)
    return DesktopGuard(api.app, port=PORT, launch_token="launch-token-value")


def client(guard, **kwargs):
    return TestClient(guard, base_url=BASE, follow_redirects=False, **kwargs)


def bootstrap(c, token="launch-token-value"):
    return c.get(f"{BOOTSTRAP_PATH}?token={token}")


def test_requests_without_session_are_refused(guard):
    c = client(guard)
    for path in ("/", "/app/", "/api/status", "/static/app.js", "/downloads/manifest.json"):
        assert c.get(path).status_code == 403, path
    assert c.get("/healthz").status_code == 200


def test_launch_token_is_single_use_and_sets_strict_cookie(guard):
    c = client(guard)
    response = bootstrap(c)
    assert response.status_code == 303 and response.headers["location"] == "/app/"
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    assert c.get("/app/").status_code == 200
    status = c.get("/api/status")
    assert status.json()["version"]
    assert status.headers["cache-control"] == "no-store"
    # The desktop identity replaces browser-session cookies entirely.
    assert "econbench_session" not in status.headers.get("set-cookie", "")
    assert bootstrap(client(guard)).status_code == 403


@pytest.mark.parametrize("token", ["", "wrong", "launch-token-valuX", "launch-token-value-extra"])
def test_invalid_launch_tokens_are_refused(guard, token):
    assert bootstrap(client(guard), token).status_code == 403
    # Failed guesses do not burn the real token.
    assert bootstrap(client(guard)).status_code == 303


def test_launch_token_requires_get(guard):
    assert client(guard).post(f"{BOOTSTRAP_PATH}?token=launch-token-value").status_code == 403


def test_forged_session_cookie_is_refused(guard):
    c = client(guard, cookies={COOKIE: "forged"})
    assert c.get("/app/").status_code == 403


@pytest.mark.parametrize(
    "host", ["localhost:43123", "127.0.0.1:1", "attacker.example", "127.0.0.1", "127.0.0.1:43123.attacker.example"]
)
def test_dns_rebinding_hosts_are_refused(guard, host):
    c = client(guard)
    bootstrap(c)
    assert c.get("/app/", headers={"Host": host}).status_code == 421


def test_new_launch_url_replaces_unused_token(guard):
    url = guard.new_launch_url()
    assert url.startswith(BASE + BOOTSTRAP_PATH)
    assert bootstrap(client(guard)).status_code == 403
    assert client(guard).get(url[len(BASE):]).status_code == 303


def test_desktop_workspace_has_stable_owner_across_restarts(guard, tmp_path):
    from econbench.schema import ExperimentConfig
    from econbench.storage import Store

    api.store = Store(tmp_path)
    first = client(guard)
    bootstrap(first)
    created = first.post(
        "/api/experiments",
        json=ExperimentConfig(periods=10, seeds=[1]).model_dump(),
        headers={"Origin": BASE},
    )
    assert created.status_code == 202, created.text
    # A restarted program has a new guard and cookie store but the same owner.
    restarted = DesktopGuard(api.app, port=PORT, launch_token="second")
    second = client(restarted)
    bootstrap(second, "second")
    ids = [job["id"] for job in second.get("/api/experiments").json()]
    assert created.json()["id"] in ids


@pytest.mark.parametrize(
    "platform,env,expected",
    [
        ("win32", {"LOCALAPPDATA": "C:/Users/a/AppData/Local"}, Path("C:/Users/a/AppData/Local/EconBench")),
        ("darwin", {}, Path("/home/a/Library/Application Support/EconBench")),
        ("linux", {"XDG_DATA_HOME": "/xdg"}, Path("/xdg/econbench")),
        ("linux", {}, Path("/home/a/.local/share/econbench")),
    ],
)
def test_platform_data_locations(platform, env, expected):
    assert user_data_dir(platform, env, Path("/home/a")) == expected


def test_linux_uses_bundled_qt_backend():
    assert gui_backend("linux") == "qt"
    assert gui_backend("win32") is None and gui_backend("darwin") is None


def test_only_one_program_per_data_folder(tmp_path):
    with SingleInstanceLock(tmp_path):
        with pytest.raises(AlreadyRunning):
            SingleInstanceLock(tmp_path).acquire()
    # Released locks can be taken again.
    SingleInstanceLock(tmp_path).acquire().release()


def test_program_self_test_passes_end_to_end(tmp_path):
    """Starts the real program in a subprocess, as CI does with the build."""
    report = tmp_path / "report.json"
    completed = subprocess.run(
        [sys.executable, "-m", "econbench.desktop", "--self-test", "--report", str(report)],
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    data = json.loads(report.read_text())
    assert data["passed"] and len(data["checks"]) >= 9


def test_second_instance_exits_without_disturbing_the_first(tmp_path):
    with SingleInstanceLock(tmp_path):
        completed = subprocess.run(
            [sys.executable, "-m", "econbench.desktop", "--self-test", "--data-dir", str(tmp_path)],
            capture_output=True,
            text=True,
            timeout=60,
        )
    assert completed.returncode == 3


@pytest.mark.parametrize("value,disabled", [("1\n", True), ("0\n", False), (None, False)])
def test_webengine_sandbox_disabled_only_when_kernel_blocks_it(tmp_path, value, disabled):
    restriction = tmp_path / "restrict"
    if value is not None:
        restriction.write_text(value)
    env = {}
    assert configure_linux_sandbox(env, str(restriction)) is disabled
    assert ("QTWEBENGINE_DISABLE_SANDBOX" in env) is disabled


def test_linux_default_graphics_avoid_glx_and_allow_overrides():
    env = {"QTWEBENGINE_CHROMIUM_FLAGS": "--disable-gpu --enable-logging"}
    window.configure_linux_graphics(env)
    assert env == {
        "QT_XCB_GL_INTEGRATION": "none",
        "QT_QUICK_BACKEND": "software",
        "QTWEBENGINE_CHROMIUM_FLAGS": "--disable-gpu --enable-logging",
    }
    defaults = {}
    window.configure_linux_graphics(defaults)
    assert defaults["QTWEBENGINE_CHROMIUM_FLAGS"] == "--disable-gpu"


@pytest.mark.parametrize("original", [None, "/system/lib"])
def test_linux_packaged_browser_uses_system_library_path(monkeypatch, original):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setenv("LD_LIBRARY_PATH", "/bundle/lib")
    if original is None:
        monkeypatch.delenv("LD_LIBRARY_PATH_ORIG", raising=False)
    else:
        monkeypatch.setenv("LD_LIBRARY_PATH_ORIG", original)

    def spawn(args, *, env):
        assert args == ["xdg-open", "file:///launch.html"]
        assert env.get("LD_LIBRARY_PATH") == original
        return SimpleNamespace(poll=lambda: None)

    monkeypatch.setattr(subprocess, "Popen", spawn)
    assert window.open_browser("file:///launch.html")
    assert os.environ["LD_LIBRARY_PATH"] == "/bundle/lib"


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux browser confinement")
@pytest.mark.parametrize("opened", [True, False])
def test_linux_browser_launch_file_is_visible_private_and_removed(tmp_path, monkeypatch, opened):
    data_dir = tmp_path / ".econbench"
    data_dir.mkdir()
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    stop = Event()
    launch_dirs = []

    def open_browser(uri):
        page = Path(url2pathname(urlsplit(uri).path))
        launch_dirs.append(page.parent)
        assert page.parent.parent == tmp_path
        assert page.parent.name.startswith("EconBench-launch-")
        assert page.parent.stat().st_mode & 0o777 == 0o700
        assert page.stat().st_mode & 0o777 == 0o600
        assert "token=secret" in page.read_text(encoding="utf-8")
        assert "secret" not in uri
        stop.set()
        return opened

    monkeypatch.setattr(window, "open_browser", open_browser)
    url = f"{BASE}{BOOTSTRAP_PATH}?token=secret"
    if opened:
        window.run_in_browser(url, stop, data_dir)
    else:
        with pytest.raises(window.WindowUnavailable):
            window.run_in_browser(url, stop, data_dir)
    assert len(launch_dirs) == 1 and not launch_dirs[0].exists()
    assert not list(data_dir.iterdir())


def test_each_launch_rotates_the_session(guard):
    first = client(guard)
    bootstrap(first)
    assert first.get("/app/").status_code == 200
    second = client(guard)
    second.get(guard.new_launch_url()[len(BASE):])
    assert second.get("/app/").status_code == 200
    # A cookie from an earlier (or stolen) launch no longer works.
    assert first.get("/app/").status_code == 403


def test_program_window_skips_the_public_landing_page(guard):
    c = client(guard)
    bootstrap(c)
    response = c.get("/")
    assert response.status_code == 303 and response.headers["location"] == "/app/"


def test_browser_launch_page_keeps_token_private(tmp_path):
    from econbench.desktop.window import write_launch_page

    url = f"{BASE}{BOOTSTRAP_PATH}?token=secret&x=\"><script>"
    page = write_launch_page(tmp_path, url)
    content = page.read_text(encoding="utf-8")
    assert "<script>" not in content and "token=secret" in content
    if os.name == "posix":
        assert page.stat().st_mode & 0o777 == 0o600
    assert write_launch_page(tmp_path, url) != page
