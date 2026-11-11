"""EconBench desktop program entry point.

    EconBench                    open the workspace in a native window
    EconBench --browser          use the default browser instead
    EconBench --self-test        run end-to-end checks headlessly, exit 0/1
    EconBench --self-test --gui  also verify the native window renders
"""

from __future__ import annotations

import argparse
import contextlib
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import secrets
import sys
import tempfile
import threading

from .. import __version__
from .paths import ensure_private_dir, user_data_dir

log = logging.getLogger("econbench.desktop")

# The program authenticates its window itself; a hosted deployment's settings
# in the user's environment must not lock them out of their own computer.
HOSTED_ONLY_SETTINGS = (
    "ECONBENCH_PASSWORD",
    "ECONBENCH_USERNAME",
    "ECONBENCH_REQUIRE_AUTH",
    "ECONBENCH_USERS_FILE",
)

EXIT_OK, EXIT_FAILED, EXIT_ALREADY_RUNNING = 0, 1, 3


def parse_args(argv=None):
    parser = argparse.ArgumentParser(prog="EconBench", description="EconBench pricing laboratory")
    parser.add_argument("--version", action="version", version=f"EconBench {__version__}")
    parser.add_argument("--browser", action="store_true", help="Open in the default browser")
    parser.add_argument("--data-dir", type=Path, help="Folder for experiments and logs")
    parser.add_argument("--self-test", action="store_true", help="Run end-to-end checks and exit")
    parser.add_argument("--gui", action="store_true", help="With --self-test: also check the window")
    parser.add_argument("--report", type=Path, help="With --self-test: write a JSON report here")
    parser.add_argument("--debug", action="store_true", help=argparse.SUPPRESS)
    return parser.parse_args(argv)


def ensure_stdio():
    """Windowed builds have no console; logging must still have somewhere to write."""
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))


def prepare_environment(data_dir: Path) -> Path:
    os.umask(0o077)
    ensure_private_dir(data_dir)
    os.environ["ECONBENCH_DATA_DIR"] = str(data_dir)
    for name in HOSTED_ONLY_SETTINGS:
        os.environ.pop(name, None)
    return data_dir


def configure_logging(data_dir: Path, debug: bool) -> Path:
    logs = ensure_private_dir(data_dir / "logs")
    path = logs / "desktop.log"
    handler = RotatingFileHandler(path, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(logging.DEBUG if debug else logging.INFO)
    return path


def build_app(server, launch_token):
    # Imported only after ECONBENCH_DATA_DIR is set: the API opens its
    # experiment registry at import time.
    from ..api import app
    from .guard import DesktopGuard

    return DesktopGuard(app, port=server.port, launch_token=launch_token)


def self_test(args, server, guard) -> int:
    from . import selftest

    results = selftest.run_checks(selftest.headless_checks(server.url("").rstrip("/"), guard.bootstrap_url()))
    if args.gui and all(r.ok for r in results):
        from .window import WindowUnavailable, run_native_window

        # The headless checks consumed the launch token; issue a fresh one.
        outcome = []
        try:
            run_native_window(guard.new_launch_url(), lambda w: outcome.append(selftest.window_check(w)))
        except WindowUnavailable as exc:
            outcome.append(selftest.CheckResult("native_window", False, str(exc), 0.0))
        results += outcome or [selftest.CheckResult("native_window", False, "window closed early", 0.0)]
    summary = selftest.report(results)
    text = json.dumps(summary, indent=2)
    print(text)
    if args.report:
        args.report.write_text(text, encoding="utf-8")
    return EXIT_OK if summary["passed"] else EXIT_FAILED


def interactive(args, guard, data_dir: Path) -> int:
    from .window import WindowUnavailable, run_in_browser, run_native_window

    url = guard.bootstrap_url()
    if not args.browser:
        try:
            run_native_window(url, debug=args.debug)
            return EXIT_OK
        except WindowUnavailable as exc:
            log.warning("%s; falling back to the default browser.", exc)
            # A window that failed after loading may have used the token.
            url = guard.new_launch_url()
    run_in_browser(url, threading.Event(), data_dir)
    return EXIT_OK


def main(argv=None) -> int:
    args = parse_args(argv)
    ensure_stdio()
    with contextlib.ExitStack() as stack:
        if args.data_dir:
            data_dir = args.data_dir
        elif args.self_test:
            # Self-tests never touch the user's real experiments.
            # Windows may still hold a just-closed file; cleanup must not fail the test.
            data_dir = Path(
                stack.enter_context(
                    tempfile.TemporaryDirectory(prefix="econbench-selftest-", ignore_cleanup_errors=True)
                )
            )
        else:
            data_dir = user_data_dir()
        prepare_environment(data_dir)
        log_path = configure_logging(data_dir, args.debug)
        log.info("EconBench %s starting with data folder %s", __version__, data_dir)

        from .instance import AlreadyRunning, SingleInstanceLock
        from .server import LocalServer

        try:
            stack.enter_context(SingleInstanceLock(data_dir))
        except AlreadyRunning as exc:
            log.warning("%s", exc)
            print(exc, file=sys.stderr)
            return EXIT_ALREADY_RUNNING
        server = LocalServer()
        guard = build_app(server, secrets.token_urlsafe(32))
        try:
            server.start(guard)
            log.info("Serving on %s", server.url())
            return self_test(args, server, guard) if args.self_test else interactive(args, guard, data_dir)
        except Exception:
            log.exception("EconBench stopped unexpectedly; see %s", log_path)
            raise
        finally:
            server.stop()
            log.info("EconBench stopped")
            logging.shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
