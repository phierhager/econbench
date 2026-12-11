"""List published portable packages without proxying private release assets."""

import os
import re
from urllib.parse import quote

import httpx


REPOSITORY = "phierhager/econbench"
RELEASES_URL = f"https://github.com/{REPOSITORY}/releases"
PLATFORMS = (
    ("Linux x86-64", "linux-x86_64", "tar.gz"),
    ("macOS Apple silicon", "macos-arm64", "tar.gz"),
    ("macOS Intel", "macos-x86_64", "tar.gz"),
    ("Windows x86-64", "windows-x86_64", "zip"),
)


def package_downloads():
    catalog = {
        "status": "unconfigured",
        "release": None,
        "checksums_url": None,
        "packages": [
            {"platform": platform, "format": extension, "filename": None, "url": None}
            for platform, _, extension in PLATFORMS
        ],
    }
    token = os.environ.get("ECONBENCH_RELEASES_TOKEN", "").strip()
    if not token:
        return catalog

    try:
        response = httpx.get(
            f"https://api.github.com/repos/{REPOSITORY}/releases",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
            },
            timeout=3.0,
        )
        response.raise_for_status()
        releases = response.json()
    except (httpx.HTTPError, ValueError):
        return {**catalog, "status": "unavailable"}

    for release in releases:
        tag = release["tag_name"]
        if (
            release["draft"]
            or release["prerelease"]
            or not re.fullmatch(r"v[0-9][A-Za-z0-9.+-]*", tag)
        ):
            continue
        version = tag[1:]
        uploaded = {
            asset["name"] for asset in release["assets"] if asset["state"] == "uploaded"
        }
        download_base = f"{RELEASES_URL}/download/{quote(tag, safe='')}"
        for package, (_, platform, extension) in zip(catalog["packages"], PLATFORMS):
            filename = f"econbench-{version}-{platform}.{extension}"
            if filename in uploaded:
                package["filename"] = filename
                package["url"] = f"{download_base}/{quote(filename, safe='')}"
        catalog["status"] = "published"
        catalog["release"] = tag
        if "SHA256SUMS.txt" in uploaded:
            catalog["checksums_url"] = f"{download_base}/SHA256SUMS.txt"
        return catalog
    return {**catalog, "status": "pending"}
