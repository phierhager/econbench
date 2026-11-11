"""Show the workspace in a native window, or the default browser as a fallback.

Windows uses Microsoft Edge WebView2, macOS uses WKWebView and Linux uses Qt
WebEngine. All three render the same HTML, so the interface is identical.
"""

from __future__ import annotations

import html
import logging
import os
from pathlib import Path
import secrets
import sys
import threading
from typing import Callable

log = logging.getLogger(__name__)

TITLE = "EconBench"
SIZE = (1320, 880)
MIN_SIZE = (960, 640)


class WindowUnavailable(RuntimeError):
    pass


def gui_backend(platform: str = sys.platform) -> str | None:
    """Pin the Linux backend to the Qt runtime bundled with the program."""
    return "qt" if platform.startswith("linux") else None


USERNS_RESTRICTION = "/proc/sys/kernel/apparmor_restrict_unprivileged_userns"


def configure_linux_sandbox(env=os.environ, restriction_file: str = USERNS_RESTRICTION) -> bool:
    """Keep Qt WebEngine starting on distributions that block its sandbox.

    Ubuntu 24.04 and later forbid the unprivileged user namespaces Chromium's
    sandbox needs, which makes Qt WebEngine abort at startup. Only then is the
    renderer sandbox disabled. The window loads nothing but this program's own
    loopback origin, and external links open in the system browser.
    """
    try:
        with open(restriction_file, encoding="ascii") as stream:
            restricted = stream.read().strip() == "1"
    except OSError:
        return False
    if restricted:
        env.setdefault("QTWEBENGINE_DISABLE_SANDBOX", "1")
        log.info("Kernel restricts user namespaces; Qt WebEngine sandbox disabled.")
    return restricted


def run_native_window(url: str, on_started: Callable | None = None, debug: bool = False) -> None:
    """Block until the user closes the window. ``on_started`` gets the window."""
    if sys.platform.startswith("linux"):
        configure_linux_sandbox()
    try:
        import webview
    except Exception as exc:  # A missing system web view is reported, not fatal.
        raise WindowUnavailable(f"Native web view is unavailable: {exc}") from exc

    # Exports are browser downloads; external links (provider key pages,
    # papers) open in the user's browser instead of replacing the app.
    webview.settings["ALLOW_DOWNLOADS"] = True
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True
    webview.settings["ALLOW_FILE_URLS"] = False
    window = webview.create_window(
        TITLE,
        url,
        width=SIZE[0],
        height=SIZE[1],
        min_size=MIN_SIZE,
        text_select=True,
    )
    try:
        webview.start(
            on_started,
            (window,) if on_started else None,
            gui=gui_backend(),
            debug=debug,
            private_mode=True,
        )
    except Exception as exc:
        raise WindowUnavailable(f"Native window failed: {exc}") from exc


def write_launch_page(directory: Path, url: str) -> Path:
    """A private file that forwards the browser to the launch URL.

    Passing the URL itself to the browser would put the launch token on a
    command line, which other local users can read. The file is created
    exclusively with owner-only permissions inside the private data folder.
    """
    path = directory / f"open-econbench-{secrets.token_hex(8)}.html"
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
        stream.write(
            "<!doctype html><meta charset=utf-8><meta name=referrer content=no-referrer>"
            f'<meta http-equiv="refresh" content="0;url={html.escape(url, quote=True)}">'
            "<title>EconBench</title>Opening EconBench…"
        )
    return path


def run_in_browser(url: str, stop: threading.Event, private_dir: Path) -> None:
    import webbrowser

    page = write_launch_page(private_dir, url)
    try:
        if not webbrowser.open(page.as_uri()):
            raise WindowUnavailable("No web browser could be opened.")
        log.info("Opened EconBench in the default browser; stop the program to exit.")
        # Give the browser time to read the page, then remove the token.
        if not stop.wait(30):
            page.unlink(missing_ok=True)
        # A timed wait keeps Ctrl+C responsive on every platform.
        while not stop.wait(0.5):
            pass
    except KeyboardInterrupt:
        pass
    finally:
        page.unlink(missing_ok=True)
