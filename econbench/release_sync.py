"""Mirror complete, checksum-verified public GitHub releases to the website."""

from __future__ import annotations

from contextlib import nullcontext
from pathlib import Path
import re
import tempfile

import httpx

from .distribution import artifact_name, parse_artifact_name
from .downloads import (
    MAX_MANIFEST_BYTES,
    DownloadCatalog,
    DownloadManifest,
    publish,
    prune_archives,
    read_checksums,
    sha256_file,
)

RELEASE_TARGETS = (("linux", "x86_64"), ("windows", "x86_64"), ("macos", "arm64"), ("macos", "x86_64"))
MAX_ARCHIVE_BYTES = 2 * 1024**3
REPOSITORY = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*/[A-Za-z0-9][A-Za-z0-9_.-]*")
STABLE_TAG = re.compile(r"v(\d+\.\d+\.\d+)")


def _download(client: httpx.Client, url: str, path: Path, size: int) -> None:
    """Stream a bounded asset into the private staging directory."""
    written = 0
    with client.stream("GET", url, follow_redirects=True) as response:
        response.raise_for_status()
        with path.open("xb") as output:
            for block in response.iter_bytes(chunk_size=1024 * 1024):
                written += len(block)
                if written > size:
                    raise ValueError(f"Release asset exceeds its published size: {path.name}")
                output.write(block)
    if written != size:
        raise ValueError(f"Incomplete release asset: {path.name}")


def sync_release(
    repository: str,
    directory: Path,
    *,
    prune: bool = False,
    client: httpx.Client | None = None,
) -> tuple[DownloadManifest, bool]:
    """Publish the latest stable release, returning its manifest and whether it changed.

    Public release assets need no GitHub credentials. A failed download, missing
    platform or checksum mismatch leaves the currently published files alone.
    Schedule one invocation at a time (for example with ``flock`` in cron).
    """
    if not REPOSITORY.fullmatch(repository):
        raise ValueError("Repository must be a public GitHub owner/repository")
    connection = nullcontext(client) if client is not None else httpx.Client(
        timeout=httpx.Timeout(60, connect=10),
        headers={"User-Agent": "EconBench-download-sync"},
    )
    with connection as client:
        response = client.get(
            f"https://api.github.com/repos/{repository}/releases/latest",
            headers={"Accept": "application/vnd.github+json"},
        )
        response.raise_for_status()
        release = response.json()
        if not isinstance(release, dict):
            raise ValueError("Invalid GitHub release metadata")
        tag = release.get("tag_name", "")
        match = STABLE_TAG.fullmatch(tag) if isinstance(tag, str) else None
        if not match or release.get("draft") is not False or release.get("prerelease") is not False:
            raise ValueError("Only published stable version tags can update downloads")
        version = match[1]
        expected = {artifact_name(version, platform, arch) for platform, arch in RELEASE_TARGETS}
        assets = release.get("assets")
        if not isinstance(assets, list) or not all(isinstance(asset, dict) for asset in assets):
            raise ValueError("Invalid GitHub release assets")
        selected = {}
        for asset in assets:
            name = asset.get("name")
            if not isinstance(name, str) or (name != "SHA256SUMS" and not parse_artifact_name(name)):
                continue
            if name in selected:
                raise ValueError(f"Duplicate release asset: {name}")
            size = asset.get("size")
            limit = MAX_MANIFEST_BYTES if name == "SHA256SUMS" else MAX_ARCHIVE_BYTES
            if asset.get("state") != "uploaded" or type(size) is not int or not 0 < size <= limit:
                raise ValueError(f"Incomplete or oversized release asset: {name}")
            selected[name] = size
        if set(selected) != expected | {"SHA256SUMS"}:
            raise ValueError("Release must contain all four desktop archives and SHA256SUMS for its tag")

        current = DownloadCatalog(lambda: directory).manifest()
        if current and STABLE_TAG.fullmatch(f"v{current.version}"):
            if tuple(map(int, current.version.split("."))) > tuple(map(int, version.split("."))):
                raise ValueError(f"Downloads already contain a newer version ({current.version}); not downgrading")

        base_url = f"https://github.com/{repository}/releases/download/{tag}"
        with tempfile.TemporaryDirectory(prefix="econbench-release-") as temporary:
            staging = Path(temporary)
            sums = staging / "SHA256SUMS"
            _download(client, f"{base_url}/SHA256SUMS", sums, selected["SHA256SUMS"])
            checksums = read_checksums(sums)
            if set(checksums) != expected or any(not re.fullmatch(r"[0-9a-f]{64}", digest) for digest in checksums.values()):
                raise ValueError("SHA256SUMS must cover exactly the four release archives")

            # A timer fetches only metadata and checksums for an unchanged release.
            # Re-hashing local files also repairs corruption without a version bump.
            if current and current.version == version and {item.filename for item in current.files} == expected:
                if all(
                    item.size == selected[item.filename]
                    and item.sha256 == checksums[item.filename]
                    and sha256_file(directory / item.filename) == item.sha256
                    for item in current.files
                ):
                    if prune:
                        prune_archives(directory, current)
                    return current, False

            archives = []
            for name in sorted(expected):
                path = staging / name
                _download(client, f"{base_url}/{name}", path, selected[name])
                if sha256_file(path) != checksums[name]:
                    raise ValueError(f"Checksum mismatch for {name}; not publishing")
                archives.append(path)
            return publish(archives, directory, prune=prune, checksums=checksums), True
