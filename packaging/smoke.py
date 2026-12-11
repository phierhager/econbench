"""Exercise the unpacked download without importing EconBench into the test."""

from http.cookiejar import CookieJar
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from urllib.error import URLError
from urllib.request import HTTPCookieProcessor, Request, build_opener


def wait_for(check, seconds=60):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        result = check()
        if result is not None:
            return result
        time.sleep(0.25)
    raise RuntimeError(f"Timed out waiting for {check.__name__}")


def smoke(archive, workdir):
    if archive.name.endswith(".tar.gz"):
        shutil.unpack_archive(archive, workdir, filter="data")
    else:
        shutil.unpack_archive(archive, workdir)
    (package,) = workdir.iterdir()
    executable = package / ("econbench.exe" if os.name == "nt" else "econbench")
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.upper().startswith(("ECONBENCH_", "PYTHON"))
    }
    env["ECONBENCH_DATA_DIR"] = str(workdir / "studies")
    result_file = workdir / "result.json"
    baseline = package / "examples" / "baseline.json"
    subprocess.run(
        [executable, "run", baseline, "--output", result_file],
        cwd=workdir, env=env, check=True, timeout=120,
    )
    result = json.loads(result_file.read_text(encoding="utf-8"))
    config = json.loads(baseline.read_text(encoding="utf-8"))
    assert len(result["runs"]) == len(config["seeds"])
    digest = result["provenance"]["implementation_sha256"]
    assert len(digest) == 64

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    client = build_opener(HTTPCookieProcessor(CookieJar()))

    def request(path, data=None):
        call = Request(
            f"http://127.0.0.1:{port}{path}",
            data=json.dumps(data).encode("utf-8") if data is not None else None,
            headers={"Content-Type": "application/json"},
        )
        with client.open(call, timeout=10) as response:
            return response.read()

    log = workdir / "server.log"
    with log.open("wb") as stream:
        process = subprocess.Popen(
            [executable, "serve", "--port", str(port)],
            cwd=workdir, env=env, stdout=stream, stderr=subprocess.STDOUT,
        )
        try:
            def health():
                if process.poll() is not None:
                    raise RuntimeError(f"Server exited with code {process.returncode}")
                try:
                    return json.loads(request("/healthz"))
                except URLError:
                    return None

            assert wait_for(health) == {"status": "ok"}
            index = request("/")
            assert b"EconBench" in index
            for asset in ("app.js", "styles.css"):
                path = f"/static/{asset}"
                assert path.encode() in index and request(path)

            config.update(periods=30, seeds=[42])
            job = json.loads(request("/api/experiments", config))
            endpoint = f"/api/experiments/{job['id']}"

            def completed_study():
                job = json.loads(request(endpoint))
                if job["status"] in {"queued", "running"}:
                    return None
                assert job["status"] == "completed", job
                return job

            wait_for(completed_study)
            export = json.loads(request(f"{endpoint}/export"))
            assert len(export["runs"]) == 1
            assert export["provenance"]["implementation_sha256"] == digest
        except Exception:
            print(log.read_text(encoding="utf-8", errors="replace"), file=sys.stderr)
            raise
        finally:
            if process.poll() is None:
                if os.name == "nt":
                    subprocess.run(
                        ["taskkill", "/pid", str(process.pid), "/t", "/f"],
                        timeout=15, check=False,
                    )
                else:
                    process.terminate()
                try:
                    process.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=15)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="econbench smoke ") as directory:
        smoke(Path(sys.argv[1]).resolve(), Path(directory))
    print("Portable package smoke test passed")
