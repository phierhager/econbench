"""Public landing page, desktop downloads and the public/private boundary."""

import json
import os

from fastapi.testclient import TestClient
import pytest

from econbench import api, feedback
from econbench.distribution import artifact_name, parse_artifact_name
from econbench.downloads import DownloadCatalog, publish, read_checksums, sha256_file
from econbench.site import is_public_path


@pytest.fixture(autouse=True)
def protected(monkeypatch, tmp_path):
    for name in ("ECONBENCH_USERS_FILE", "ECONBENCH_REQUIRE_AUTH", "ECONBENCH_USERNAME", "ECONBENCH_RELEASES_URL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("ECONBENCH_PASSWORD", "workspace-secret")
    monkeypatch.setenv("ECONBENCH_DOWNLOADS_DIR", str(tmp_path / "downloads"))


@pytest.fixture
def client():
    return TestClient(api.app, base_url="https://testserver")


def archive(tmp_path, platform, arch="x86_64", version="1.2.3", content=b"binary"):
    path = tmp_path / "build" / artifact_name(version, platform, arch)
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(content)
    return path


@pytest.mark.parametrize(
    "path", ["/", "/site/landing.js", "/site/landing.css", "/robots.txt", "/downloads/manifest.json", "/healthz"]
)
def test_public_site_needs_no_login(client, path):
    assert client.get(path).status_code == 200


@pytest.mark.parametrize(
    "path",
    [
        "/app/",
        "/static/app.js",
        "/api/status",
        "/site/../static/app.js",
        "/site/%2e%2e/static/app.js",
        "/downloads/../api/status",
        "/downloads/..%2fexperiments.sqlite3",
        "//api/status",
    ],
)
def test_workspace_and_traversal_attempts_stay_private(client, path):
    response = client.get(path)
    assert response.status_code in (401, 404)
    assert "<div id=\"app\">" not in response.text


def test_public_paths_only_allow_reads(client):
    assert client.post("/").status_code == 401
    assert client.delete("/downloads/manifest.json").status_code == 401


def test_feedback_submits_privately_without_workspace_login(client, monkeypatch):
    recipient = "private@example.test"
    monkeypatch.setenv("ECONBENCH_FEEDBACK_RECIPIENT", recipient)
    monkeypatch.setattr(feedback, "_reserve_submission", lambda: True)
    delivered = []
    monkeypatch.setattr(feedback, "_send_report", lambda *report: delivered.append(report))
    message = "Clicking Export leaves the page blank."
    page = client.get("/feedback")
    assert page.status_code == 200 and recipient not in page.text
    assert "form-action 'self'" in page.headers["content-security-policy"]
    assert client.post(
        "/feedback", data={"message": message}, headers={"Origin": "https://example.test"}
    ).status_code == 403
    assert client.post(
        "/feedback", data={"message": "short"}, headers={"Origin": "https://testserver"}
    ).status_code == 422
    assert delivered == []
    result = client.post(
        "/feedback", data={"message": message}, headers={"Origin": "https://testserver"}
    )
    assert result.status_code == 200 and "Your bug report was submitted." in result.text
    assert recipient not in result.text
    assert delivered == [(recipient, message)]
    assert client.get("/app/").status_code == 401


@pytest.mark.parametrize(
    "path,public",
    [
        ("/", True),
        ("/site/x.css", True),
        ("/downloads/a.zip", True),
        ("/app/", False),
        ("/api/status", False),
        ("/site/../api", False),
        ("/site/.hidden", False),
        ("/site//x", False),
        ("/site\\x", False),
        ("/sitex", False),
        ("/downloads", False),
    ],
)
def test_public_path_allow_list(path, public):
    assert is_public_path(path) is public


def test_api_documentation_is_disabled(client):
    auth = ("econbench", "workspace-secret")
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path, auth=auth).status_code == 404


def test_landing_and_workspace_have_appropriate_policies(client):
    landing = client.get("/")
    assert "Download" in landing.text
    csp = landing.headers["content-security-policy"]
    assert "unsafe-inline" not in csp and "default-src 'none'" in csp
    assert landing.headers["cross-origin-opener-policy"] == "same-origin"
    assert landing.headers["strict-transport-security"] == "max-age=31536000"
    assert "set-cookie" not in landing.headers
    workspace = client.get("/app/", auth=("econbench", "workspace-secret"))
    assert workspace.status_code == 200 and '<div id="app">' in workspace.text
    assert "frame-ancestors 'none'" in workspace.headers["content-security-policy"]
    redirect = client.get("/app", follow_redirects=False, auth=("econbench", "workspace-secret"))
    assert redirect.headers["location"] == "/app/"


def test_no_published_builds_has_no_private_release_link(client):
    data = client.get("/downloads/manifest.json").json()
    assert data["available"] is False and data["files"] == []
    assert data["releases_url"] is None


def test_published_builds_are_listed_and_downloadable(client, tmp_path):
    builds = [archive(tmp_path, p) for p in ("linux", "windows", "macos")]
    publish(builds, tmp_path / "downloads")
    data = client.get("/downloads/manifest.json").json()
    assert data["available"] and data["version"] == "1.2.3"
    assert {f["platform"] for f in data["files"]} == {"linux", "windows", "macos"}
    item = next(f for f in data["files"] if f["platform"] == "windows")
    response = client.get(item["url"])
    assert response.status_code == 200 and response.content == b"binary"
    assert response.headers["content-disposition"].startswith("attachment")
    assert response.headers["x-checksum-sha256"] == item["sha256"]


def test_only_listed_files_are_served(client, tmp_path):
    publish([archive(tmp_path, "linux")], tmp_path / "downloads")
    unlisted = tmp_path / "downloads" / artifact_name("1.2.3", "windows", "x86_64")
    unlisted.write_bytes(b"planted")
    assert client.get(f"/downloads/{unlisted.name}").status_code == 404
    assert client.get("/downloads/manifest.json.bak").status_code == 404


def test_tampered_downloads_are_withdrawn(client, tmp_path):
    publish([archive(tmp_path, "linux")], tmp_path / "downloads")
    published = tmp_path / "downloads" / artifact_name("1.2.3", "linux", "x86_64")
    published.write_bytes(b"replaced with something longer")
    assert client.get("/downloads/manifest.json").json()["available"] is False
    assert client.get(f"/downloads/{published.name}").status_code == 404


@pytest.mark.skipif(os.name == "nt", reason="Symlinks need privileges on Windows")
def test_symlinked_downloads_are_rejected(tmp_path):
    directory = tmp_path / "downloads"
    publish([archive(tmp_path, "linux")], directory)
    name = artifact_name("1.2.3", "linux", "x86_64")
    secret = tmp_path / "secret"
    secret.write_bytes(b"binary")
    (directory / name).unlink()
    (directory / name).symlink_to(secret)
    assert DownloadCatalog(lambda: directory).manifest() is None


@pytest.mark.parametrize(
    "change",
    [
        {"filename": "../../etc/passwd"},
        {"filename": "EconBench-1.2.3-windows-x86_64.zip"},  # platform mismatch
        {"sha256": "not-a-digest"},
        {"unexpected": True},
    ],
)
def test_invalid_manifests_offer_nothing(tmp_path, change):
    directory = tmp_path / "downloads"
    publish([archive(tmp_path, "linux")], directory)
    manifest = json.loads((directory / "manifest.json").read_text())
    manifest["files"][0].update(change)
    (directory / "manifest.json").write_text(json.dumps(manifest))
    assert DownloadCatalog(lambda: directory).manifest() is None


def test_publish_rejects_mixed_or_foreign_archives(tmp_path):
    with pytest.raises(ValueError):
        publish([archive(tmp_path, "linux"), archive(tmp_path, "macos", version="2.0.0")], tmp_path / "d")
    other = tmp_path / "build" / "malware.exe"
    other.write_bytes(b"x")
    with pytest.raises(ValueError):
        publish([other], tmp_path / "d")


def test_publish_prune_removes_previous_versions(tmp_path):
    directory = tmp_path / "downloads"
    publish([archive(tmp_path, "linux", version="1.0.0")], directory)
    publish([archive(tmp_path, "linux", version="1.1.0")], directory, prune=True)
    names = sorted(p.name for p in directory.iterdir() if not p.name.startswith("manifest"))
    assert names == [artifact_name("1.1.0", "linux", "x86_64")]


def test_release_names_round_trip():
    for platform in ("windows", "macos", "linux"):
        for arch in ("x86_64", "arm64"):
            name = artifact_name("0.1.0", platform, arch)
            assert parse_artifact_name(name) == {
                "version": "0.1.0",
                "platform": platform,
                "arch": arch,
                "ext": "tar.gz" if platform == "linux" else "zip",
            }
    for bad in ("EconBench-0.1.0-linux-x86_64.zip", "EconBench-0.1.0-linux-x86_64.tar.gz.exe", "x/EconBench-0.1.0-linux-x86_64.tar.gz"):
        assert parse_artifact_name(bad) is None


def test_publish_requires_matching_release_checksums(tmp_path):
    build = archive(tmp_path, "linux")
    sums = tmp_path / "SHA256SUMS"
    sums.write_text(f"{sha256_file(build)}  {build.name}\n")
    publish([build], tmp_path / "ok", checksums=read_checksums(sums))
    sums.write_text(f"{'0' * 64}  {build.name}\n")
    with pytest.raises(ValueError, match="Checksum"):
        publish([build], tmp_path / "bad", checksums=read_checksums(sums))
    assert not (tmp_path / "bad" / "manifest.json").exists()
    with pytest.raises(ValueError, match="Checksum"):
        publish([build], tmp_path / "unlisted", checksums={})


def test_publish_command_line(tmp_path):
    import subprocess
    import sys

    build = archive(tmp_path, "macos", arch="arm64")
    sums = tmp_path / "SHA256SUMS"
    sums.write_text(f"{sha256_file(build)}  {build.name}\n")
    completed = subprocess.run(
        [sys.executable, "-m", "econbench.cli", "publish-downloads", str(build),
         "--dest", str(tmp_path / "site"), "--checksums", str(sums)],
        capture_output=True, text=True, timeout=60,
    )
    assert completed.returncode == 0, completed.stderr
    assert build.name in completed.stdout
    assert DownloadCatalog(lambda: tmp_path / "site").manifest().files[0].arch == "arm64"


@pytest.mark.parametrize("path", ["/downloads/manifest.json/", "/downloads/anything/", "/site/landing.js/"])
def test_trailing_slashes_never_echo_the_host_header(client, path):
    response = client.get(path, headers={"Host": "attacker.example"}, follow_redirects=False)
    assert response.status_code not in (301, 302, 307, 308)
    assert "attacker.example" not in response.headers.get("location", "")


@pytest.mark.parametrize("path", ["/", "/healthz", "/robots.txt", "/favicon.ico", "/downloads/manifest.json", "/site/landing.css"])
def test_public_paths_answer_head(client, path):
    response = client.head(path)
    assert response.status_code == 200 and response.content == b""


@pytest.mark.skipif(os.name != "posix", reason="POSIX permissions")
def test_published_files_are_world_readable_but_not_writable(tmp_path):
    directory = tmp_path / "downloads"
    publish([archive(tmp_path, "linux")], directory)
    for path in directory.iterdir():
        assert path.stat().st_mode & 0o777 == 0o644
    assert not [p for p in directory.iterdir() if p.name.startswith(".")]


def test_publish_command_requires_release_checksums(tmp_path):
    import subprocess
    import sys

    completed = subprocess.run(
        [sys.executable, "-m", "econbench.cli", "publish-downloads", str(archive(tmp_path, "linux"))],
        capture_output=True, text=True, timeout=60,
    )
    assert completed.returncode != 0 and "--checksums" in completed.stderr
