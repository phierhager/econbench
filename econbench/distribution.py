"""Desktop release naming shared by the build, publishing and download code.

One registry defines every supported desktop platform. The builder names
archives with it, the publisher validates them with it, and the web server only
offers files that match it.
"""

from __future__ import annotations

from dataclasses import dataclass
import platform as _platform
import re
import sys

APP_NAME = "EconBench"


@dataclass(frozen=True)
class DesktopPlatform:
    key: str
    label: str
    archive: str  # File extension of the downloadable archive.
    instructions: str


PLATFORMS: dict[str, DesktopPlatform] = {
    p.key: p
    for p in (
        DesktopPlatform(
            "windows",
            "Windows",
            "zip",
            "Unzip, then open EconBench.exe in the EconBench folder. If SmartScreen warns about an unrecognised app, verify the checksum against the GitHub release, then choose More info and Run anyway.",
        ),
        DesktopPlatform(
            "macos",
            "macOS",
            "zip",
            "Unzip and move EconBench.app to Applications. If macOS blocks the first launch, verify the checksum against the GitHub release, then choose Open Anyway in System Settings, Privacy & Security.",
        ),
        DesktopPlatform(
            "linux",
            "Linux",
            "tar.gz",
            "Extract with tar -xzf, then run ./EconBench/EconBench. Requires a desktop with glibc 2.35 or newer (Ubuntu 22.04+, Fedora 36+).",
        ),
    )
}
ARCHITECTURES = ("x86_64", "arm64")

_VERSION = r"\d+\.\d+\.\d+(?:[-.+][0-9A-Za-z.]+)?"
ARTIFACT_PATTERN = re.compile(
    rf"^{APP_NAME}-(?P<version>{_VERSION})-(?P<platform>windows|macos|linux)"
    rf"-(?P<arch>x86_64|arm64)\.(?P<ext>zip|tar\.gz)$"
)


def current_platform() -> str:
    if sys.platform.startswith("win"):
        return "windows"
    if sys.platform == "darwin":
        return "macos"
    if sys.platform.startswith("linux"):
        return "linux"
    raise RuntimeError(f"Unsupported desktop platform: {sys.platform}")


def current_arch() -> str:
    machine = _platform.machine().lower()
    if machine in ("x86_64", "amd64"):
        return "x86_64"
    if machine in ("arm64", "aarch64"):
        return "arm64"
    raise RuntimeError(f"Unsupported CPU architecture: {machine}")


def artifact_name(version: str, platform_key: str, arch: str) -> str:
    name = f"{APP_NAME}-{version}-{platform_key}-{arch}.{PLATFORMS[platform_key].archive}"
    if not parse_artifact_name(name):
        raise ValueError(f"Invalid release name: {name}")
    return name


def parse_artifact_name(name: str) -> dict | None:
    """Return the name's components, or None for anything not a release archive."""
    match = ARTIFACT_PATTERN.fullmatch(name)
    if not match:
        return None
    parts = match.groupdict()
    if PLATFORMS[parts["platform"]].archive != parts["ext"]:
        return None
    return parts
