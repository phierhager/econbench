"""Serve published portable packages from the private release repository."""

import os
import re
from urllib.parse import quote, urlsplit

import httpx
from fastapi import HTTPException
from fastapi.responses import RedirectResponse, StreamingResponse
from starlette.background import BackgroundTasks


RELEASES_API = "https://api.github.com/repos/phierhager/econbench/releases"
RELEASE_TAG = re.compile(r"v[0-9][A-Za-z0-9.+-]*")
CHECKSUMS = "SHA256SUMS.txt"
PLATFORMS = (
    ("Linux x86-64", "linux-x86_64", "tar.gz"),
    ("macOS Apple silicon", "macos-arm64", "tar.gz"),
    ("macOS Intel", "macos-x86_64", "tar.gz"),
    ("Windows x86-64", "windows-x86_64", "zip"),
)


def release_token():
    return os.environ.get("ECONBENCH_RELEASES_TOKEN", "").strip()


def github_headers(token, accept="application/vnd.github+json"):
    return {"Authorization": f"Bearer {token}", "Accept": accept}


def published_assets(release):
    tag = release["tag_name"]
    if release["draft"] or release["prerelease"] or not RELEASE_TAG.fullmatch(tag):
        return {}
    names = {
        package_filename(tag, platform, extension) for _, platform, extension in PLATFORMS
    }
    names.add(CHECKSUMS)
    return {
        asset["name"]: asset["id"]
        for asset in release["assets"]
        if asset["state"] == "uploaded" and asset["name"] in names
    }


def package_filename(tag, platform, extension):
    return f"econbench-{tag[1:]}-{platform}.{extension}"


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
    token = release_token()
    if not token:
        return catalog

    try:
        response = httpx.get(
            RELEASES_API,
            headers=github_headers(token),
            timeout=3.0,
        )
        response.raise_for_status()
        releases = response.json()
    except (httpx.HTTPError, ValueError):
        return {**catalog, "status": "unavailable"}

    for release in releases:
        tag = release["tag_name"]
        assets = published_assets(release)
        if not assets:
            continue
        download_base = f"/api/downloads/{quote(tag, safe='')}"
        for package, (_, platform, extension) in zip(catalog["packages"], PLATFORMS):
            filename = package_filename(tag, platform, extension)
            if filename in assets:
                package["filename"] = filename
                package["url"] = f"{download_base}/{quote(filename, safe='')}"
        catalog["status"] = "published"
        catalog["release"] = tag
        if CHECKSUMS in assets:
            catalog["checksums_url"] = f"{download_base}/{CHECKSUMS}"
        return catalog
    return {**catalog, "status": "pending"}


def download_package(tag, filename):
    token = release_token()
    valid_names = {
        package_filename(tag, platform, extension) for _, platform, extension in PLATFORMS
    }
    valid_names.add(CHECKSUMS)
    if not token or not RELEASE_TAG.fullmatch(tag) or filename not in valid_names:
        raise HTTPException(404, "Package not found")
    try:
        response = httpx.get(
            f"{RELEASES_API}/tags/{quote(tag, safe='')}",
            headers=github_headers(token),
            timeout=3.0,
        )
        if response.status_code == 404:
            raise HTTPException(404, "Package not found")
        response.raise_for_status()
        release = response.json()
    except (httpx.HTTPError, ValueError):
        raise HTTPException(502, "Cannot reach the package repository") from None

    asset_id = published_assets(release).get(filename)
    if release["tag_name"] != tag or not asset_id:
        raise HTTPException(404, "Package not found")

    client = httpx.Client(timeout=15.0, follow_redirects=False)
    try:
        request = client.build_request(
            "GET",
            f"{RELEASES_API}/assets/{asset_id}",
            headers={
                **github_headers(token, "application/octet-stream"),
                "Accept-Encoding": "identity",
            },
        )
        asset = client.send(request, stream=True)
    except httpx.HTTPError:
        client.close()
        raise HTTPException(502, "Cannot download the package") from None

    headers = {"Cache-Control": "no-store"}
    if asset.status_code == 302:
        location = asset.headers.get("location", "")
        asset.close()
        client.close()
        destination = urlsplit(location)
        if destination.scheme == "https" and (destination.hostname or "").endswith(
            ".githubusercontent.com"
        ):
            return RedirectResponse(location, status_code=302, headers=headers)
        raise HTTPException(502, "Cannot download the package")
    if asset.status_code == 200 and not asset.headers.get("content-type", "").startswith(
        "application/json"
    ):
        headers["Content-Disposition"] = f'attachment; filename="{filename}"'
        if size := asset.headers.get("content-length"):
            headers["Content-Length"] = size
        if encoding := asset.headers.get("content-encoding"):
            headers["Content-Encoding"] = encoding
        cleanup = BackgroundTasks()
        cleanup.add_task(asset.close)
        cleanup.add_task(client.close)
        return StreamingResponse(
            asset.iter_raw(),
            media_type="application/octet-stream",
            headers=headers,
            background=cleanup,
        )
    asset.close()
    client.close()
    raise HTTPException(502, "Cannot download the package")
