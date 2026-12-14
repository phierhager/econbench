"""Validated catalogue of published desktop downloads.

The server never maps a URL to a path directly. A download is offered only when
it appears in ``manifest.json``, has a release-archive name, exists as a regular
file inside the downloads directory and still has the published size. Publishing
(``econbench publish-downloads`` or ``econbench sync-downloads``) computes the
SHA-256 digests shown to users.
"""

from __future__ import annotations

from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import tempfile
import threading
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .distribution import PLATFORMS, parse_artifact_name

MANIFEST = "manifest.json"
MAX_MANIFEST_BYTES = 64 * 1024


class DownloadFile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    filename: str = Field(max_length=128)
    platform: Literal["windows", "macos", "linux"]
    arch: Literal["x86_64", "arm64"]
    size: int = Field(gt=0, le=2 * 1024**3)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def consistent_name(self):
        parts = parse_artifact_name(self.filename)
        if not parts or (parts["platform"], parts["arch"]) != (self.platform, self.arch):
            raise ValueError("Filename does not match the release naming scheme")
        return self


class DownloadManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    version: str = Field(pattern=r"^\d+\.\d+\.\d+(?:[-.+][0-9A-Za-z.]+)?$", max_length=64)
    published_at: datetime
    files: tuple[DownloadFile, ...] = Field(max_length=16)

    @field_validator("files")
    @classmethod
    def unique(cls, files):
        if len({f.filename for f in files}) != len(files):
            raise ValueError("Duplicate download")
        if len({(f.platform, f.arch) for f in files}) != len(files):
            raise ValueError("Duplicate platform build")
        return files


def downloads_dir() -> Path:
    configured = os.getenv("ECONBENCH_DOWNLOADS_DIR")
    if configured:
        return Path(configured)
    return Path(os.getenv("ECONBENCH_DATA_DIR", ".econbench")) / "downloads"


def releases_url() -> str | None:
    url = os.getenv("ECONBENCH_RELEASES_URL", "")
    return url if url.startswith("https://") else None


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _regular_file(directory: Path, name: str) -> Path | None:
    """Resolve a listed file without following links out of the directory."""
    path = directory / name
    try:
        if path.is_symlink() or not path.is_file():
            return None
        if path.resolve().parent != directory.resolve():
            return None
    except OSError:
        return None
    return path


class DownloadCatalog:
    """Reloads the manifest when it changes; invalid manifests offer nothing."""

    def __init__(self, directory_factory=downloads_dir):
        self.directory_factory = directory_factory
        self._lock = threading.Lock()
        self._cached: tuple[tuple, DownloadManifest | None] | None = None

    def manifest(self) -> DownloadManifest | None:
        directory = self.directory_factory()
        path = directory / MANIFEST
        try:
            stat = path.stat()
            key = (str(directory), stat.st_mtime_ns, stat.st_size)
        except OSError:
            return None
        with self._lock:
            if self._cached and self._cached[0] == key:
                return self._cached[1]
            manifest = self._load(directory, path, stat.st_size)
            self._cached = (key, manifest)
            return manifest

    @staticmethod
    def _load(directory, path, size):
        if size > MAX_MANIFEST_BYTES or path.is_symlink():
            return None
        try:
            manifest = DownloadManifest.model_validate(json.loads(path.read_bytes()))
        except (OSError, ValueError):
            return None
        for item in manifest.files:
            file = _regular_file(directory, item.filename)
            if file is None or file.stat().st_size != item.size:
                return None
        return manifest

    def file(self, filename: str) -> tuple[DownloadFile, Path] | None:
        manifest = self.manifest()
        if manifest is None:
            return None
        for item in manifest.files:
            if item.filename == filename:
                path = _regular_file(self.directory_factory(), filename)
                if path is not None and path.stat().st_size == item.size:
                    return item, path
        return None

    def public(self) -> dict:
        manifest = self.manifest()
        files = []
        if manifest is not None:
            for item in manifest.files:
                platform = PLATFORMS[item.platform]
                files.append(
                    {
                        **item.model_dump(),
                        "label": platform.label,
                        "instructions": platform.instructions,
                        "url": f"/downloads/{item.filename}",
                    }
                )
        return {
            "available": bool(files),
            "version": manifest.version if manifest else None,
            "published_at": manifest.published_at.isoformat() if manifest else None,
            "files": files,
            "releases_url": releases_url(),
        }


def write_manifest(directory: Path, manifest: DownloadManifest) -> None:
    """Atomically replace the manifest so the server never reads a partial one."""
    data = manifest.model_dump_json(indent=2).encode()
    descriptor, temporary = tempfile.mkstemp(dir=directory, prefix=".manifest-")
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
            if hasattr(os, "fchmod"):
                os.fchmod(stream.fileno(), 0o644)
        os.replace(temporary, directory / MANIFEST)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def read_checksums(path: Path) -> dict[str, str]:
    """Parse ``sha256sum`` output (``<digest>  <name>``) as published with releases."""
    checksums = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        digest, _, name = line.partition("  ")
        name = name.lstrip("*")
        if len(digest) != 64 or not parse_artifact_name(name):
            raise ValueError(f"Malformed checksum line: {line!r}")
        checksums[name] = digest.lower()
    return checksums


def publish(
    artifacts: list[Path],
    directory: Path,
    *,
    prune: bool = False,
    checksums: dict[str, str] | None = None,
) -> DownloadManifest:
    """Copy release archives into ``directory`` and atomically publish them.

    All archives must be one version. With ``checksums`` (the release's
    SHA256SUMS), every archive must be listed and match before anything is
    published. Copies are written to a temporary name first, so visitors never
    download a partially copied file.
    """
    import shutil
    from datetime import timezone

    if not artifacts:
        raise ValueError("No release archives given")
    entries, versions = [], set()
    for source in artifacts:
        parts = parse_artifact_name(source.name)
        if parts is None:
            raise ValueError(f"Not a release archive name: {source.name}")
        if source.is_symlink() or not source.is_file():
            raise ValueError(f"Not a regular file: {source}")
        versions.add(parts["version"])
        entries.append((source, parts))
    if len(versions) != 1:
        raise ValueError(f"Archives mix versions: {sorted(versions)}")
    if checksums is not None:
        for source, _ in entries:
            if checksums.get(source.name) != sha256_file(source):
                raise ValueError(f"Checksum missing or wrong for {source.name}; not publishing")
    directory.mkdir(parents=True, exist_ok=True)
    files = []
    for source, parts in entries:
        target = directory / source.name
        # A fresh exclusive temporary file: a planted link at a predictable
        # name can never redirect the copy or its permission change.
        descriptor, temporary = tempfile.mkstemp(dir=directory, prefix=".partial-")
        try:
            with os.fdopen(descriptor, "wb") as output, open(source, "rb") as stream:
                shutil.copyfileobj(stream, output, 1024 * 1024)
                output.flush()
                os.fsync(output.fileno())
                if hasattr(os, "fchmod"):  # On the open file, never a path.
                    os.fchmod(output.fileno(), 0o644)
            os.replace(temporary, target)
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise
        files.append(
            DownloadFile(
                filename=source.name,
                platform=parts["platform"],
                arch=parts["arch"],
                size=target.stat().st_size,
                sha256=sha256_file(target),
            )
        )
    manifest = DownloadManifest(
        version=versions.pop(),
        published_at=datetime.now(timezone.utc),
        files=tuple(sorted(files, key=lambda f: (f.platform, f.arch))),
    )
    write_manifest(directory, manifest)
    if prune:
        prune_archives(directory, manifest)
    return manifest


def prune_archives(directory: Path, manifest: DownloadManifest) -> None:
    """Remove only recognized release archives outside the current manifest."""
    keep = {f.filename for f in manifest.files}
    for old in directory.iterdir():
        if parse_artifact_name(old.name) and old.name not in keep:
            old.unlink()
