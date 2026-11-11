"""Run the ASGI application on a private loopback port in a background thread."""

from __future__ import annotations

import socket
import threading
import time

import uvicorn

LOOPBACK = "127.0.0.1"


class ServerStartError(RuntimeError):
    pass


class LocalServer:
    """Bind first so the port is known before the guarded app is built."""

    def __init__(self, host: str = LOOPBACK):
        self._socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._socket.bind((host, 0))
        self.host, self.port = self._socket.getsockname()[:2]
        self._server: uvicorn.Server | None = None
        self._thread: threading.Thread | None = None

    def start(self, app, timeout: float = 30.0) -> None:
        config = uvicorn.Config(
            app,
            log_config=None,  # The program configures logging itself.
            lifespan="on",
            server_header=False,
            date_header=False,
            limit_concurrency=100,
            timeout_keep_alive=5,
            access_log=False,
        )
        self._server = uvicorn.Server(config)
        self._thread = threading.Thread(
            target=self._server.run,
            kwargs={"sockets": [self._socket]},
            name="econbench-server",
            daemon=True,
        )
        self._thread.start()
        deadline = time.monotonic() + timeout
        while not self._server.started:
            if not self._thread.is_alive():
                raise ServerStartError("The local EconBench server stopped during startup.")
            if time.monotonic() > deadline:
                self.stop()
                raise ServerStartError("The local EconBench server did not start in time.")
            time.sleep(0.02)

    def stop(self, timeout: float = 15.0) -> None:
        if self._server is not None:
            self._server.should_exit = True
        if self._thread is not None:
            self._thread.join(timeout)
        self._socket.close()

    def url(self, path: str = "/") -> str:
        return f"http://{self.host}:{self.port}{path}"
