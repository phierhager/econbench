"""Scheduled release updates preserve the website until every asset is verified."""

import hashlib

import httpx
import pytest

from econbench.distribution import artifact_name
from econbench.downloads import DownloadCatalog, publish
from econbench.release_sync import sync_release

REPOSITORY = "phierhager/econbench"
TARGETS = (("linux", "x86_64"), ("windows", "x86_64"), ("macos", "arm64"), ("macos", "x86_64"))


def release_files(version):
    files = {
        artifact_name(version, platform, arch): f"{version} {platform} {arch}".encode()
        for platform, arch in TARGETS
    }
    files["SHA256SUMS"] = "".join(
        f"{hashlib.sha256(content).hexdigest()}  {name}\n" for name, content in files.items()
    ).encode()
    return files


def seed_downloads(tmp_path, version="1.0.0"):
    source = tmp_path / "builds"
    source.mkdir(exist_ok=True)
    paths = []
    for name, content in release_files(version).items():
        if name != "SHA256SUMS":
            path = source / name
            path.write_bytes(content)
            paths.append(path)
    directory = tmp_path / "downloads"
    publish(paths, directory)
    return directory


@pytest.fixture
def github():
    files = release_files("1.2.3")
    release = {
        "tag_name": "v1.2.3",
        "draft": False,
        "prerelease": False,
        "assets": [
            {"name": name, "size": len(content), "state": "uploaded"}
            for name, content in files.items()
        ],
    }
    requests = []

    def handle(request):
        requests.append(request)
        if request.url == f"https://api.github.com/repos/{REPOSITORY}/releases/latest":
            return httpx.Response(200, json=release)
        name = request.url.path.rsplit("/", 1)[-1]
        assert str(request.url) == f"https://github.com/{REPOSITORY}/releases/download/v1.2.3/{name}"
        assert "authorization" not in request.headers
        content = files[name]
        return content if isinstance(content, httpx.Response) else httpx.Response(200, content=content)

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        yield client, release, files, requests


def test_sync_publishes_complete_release_and_repeated_runs_skip_archives(tmp_path, github):
    client, release, files, requests = github
    directory = tmp_path / "downloads"
    catalog = DownloadCatalog(lambda: directory)
    assert catalog.manifest() is None
    # Asset URLs in metadata cannot redirect the sync to a different source.
    for asset in release["assets"]:
        asset["browser_download_url"] = "http://127.0.0.1/private"

    manifest, changed = sync_release(REPOSITORY, directory, client=client)
    assert changed and manifest.version == "1.2.3"
    assert len(manifest.files) == 4
    assert catalog.public()["available"] is True
    for item in manifest.files:
        assert (directory / item.filename).read_bytes() == files[item.filename]

    requests.clear()
    again, changed = sync_release(REPOSITORY, directory, client=client)
    assert not changed and again == manifest
    assert len(requests) == 2  # Release metadata and SHA256SUMS only.


@pytest.mark.parametrize("failure", ["checksum", "truncated", "http", "platform", "sums", "tag"])
def test_failed_update_keeps_existing_manifest_and_downloads(tmp_path, github, failure):
    client, release, files, requests = github
    directory = seed_downloads(tmp_path)
    before = {path.name: path.read_bytes() for path in directory.iterdir()}
    archive = release["assets"][0]["name"]
    if failure == "checksum":
        files[archive] = b"!" * len(files[archive])
    elif failure == "truncated":
        files[archive] = files[archive][:-1]
    elif failure == "http":
        files[archive] = httpx.Response(503)
    elif failure == "platform":
        release["assets"].pop(0)
    elif failure == "sums":
        release["assets"] = [asset for asset in release["assets"] if asset["name"] != "SHA256SUMS"]
    else:
        release["tag_name"] = "v1.2.4"

    with pytest.raises((ValueError, httpx.HTTPError)):
        sync_release(REPOSITORY, directory, prune=True, client=client)
    assert {path.name: path.read_bytes() for path in directory.iterdir()} == before
    assert DownloadCatalog(lambda: directory).manifest().version == "1.0.0"


@pytest.mark.parametrize("flag", ["draft", "prerelease"])
def test_unpublished_and_prerelease_builds_are_not_offered(tmp_path, github, flag):
    client, release, files, requests = github
    release[flag] = True
    with pytest.raises(ValueError, match="published stable"):
        sync_release(REPOSITORY, tmp_path / "downloads", client=client)
    assert len(requests) == 1


def test_sync_never_downgrades_a_newer_local_release(tmp_path, github):
    client, release, files, requests = github
    directory = seed_downloads(tmp_path, "2.0.0")
    with pytest.raises(ValueError, match="not downgrading"):
        sync_release(REPOSITORY, directory, client=client)
    assert DownloadCatalog(lambda: directory).manifest().version == "2.0.0"


def test_sync_repairs_same_size_corruption(tmp_path, github):
    client, release, files, requests = github
    directory = tmp_path / "downloads"
    manifest, _ = sync_release(REPOSITORY, directory, client=client)
    path = directory / manifest.files[0].filename
    path.write_bytes(b"!" * path.stat().st_size)
    _, changed = sync_release(REPOSITORY, directory, client=client)
    assert changed and path.read_bytes() == files[path.name]


def test_pruning_also_applies_to_an_unchanged_release(tmp_path, github):
    client, release, files, requests = github
    directory = seed_downloads(tmp_path)
    sync_release(REPOSITORY, directory, client=client)
    old = directory / artifact_name("1.0.0", "linux", "x86_64")
    assert old.is_file()
    _, changed = sync_release(REPOSITORY, directory, prune=True, client=client)
    assert not changed and not old.exists()
    assert len(DownloadCatalog(lambda: directory).manifest().files) == 4


@pytest.mark.parametrize("repository", ["../econbench", "owner/repo/extra", "https://github.com/owner/repo"])
def test_repository_cannot_change_the_github_api_origin(tmp_path, repository):
    with pytest.raises(ValueError, match="owner/repository"):
        sync_release(repository, tmp_path / "downloads")
