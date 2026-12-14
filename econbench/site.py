"""Public website: landing page, desktop downloads, feedback and crawler policy."""

from pathlib import Path

from fastapi import APIRouter, FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from . import feedback
from .downloads import DownloadCatalog

SITE = Path(__file__).parent / "static" / "site"
PUBLIC_EXACT = frozenset({"/", "/healthz", "/favicon.ico", "/robots.txt", feedback.PATH})
PUBLIC_PREFIXES = ("/site/", "/downloads/")
PUBLIC_METHODS = frozenset({"GET", "HEAD"})

catalog = DownloadCatalog()
router = APIRouter(include_in_schema=False)


def is_public_path(path: str) -> bool:
    """Exact allow-list; ambiguous paths are never public."""
    if "\\" in path or "//" in path or "/." in path or "\x00" in path:
        return False
    return path in PUBLIC_EXACT or path.startswith(PUBLIC_PREFIXES)


def is_public_request(scope) -> bool:
    method, path = scope.get("method"), scope.get("path", "")
    return (method == "POST" and path == feedback.PATH) or (
        method in PUBLIC_METHODS and is_public_path(path)
    )


@router.api_route("/", methods=["GET", "HEAD"])
def landing():
    return FileResponse(SITE / "index.html", headers={"Cache-Control": "no-cache"})


@router.api_route("/robots.txt", methods=["GET", "HEAD"])
def robots():
    return PlainTextResponse("User-agent: *\nDisallow: /app/\nDisallow: /api/\nDisallow: /downloads/\n")


@router.api_route("/downloads/manifest.json", methods=["GET", "HEAD"])
def download_manifest():
    return JSONResponse(catalog.public(), headers={"Cache-Control": "no-cache"})


@router.api_route("/downloads/{filename}", methods=["GET", "HEAD"])
def download(filename: str):
    found = catalog.file(filename)
    if found is None:
        raise HTTPException(404, "Download not found")
    item, path = found
    return FileResponse(
        path,
        media_type="application/zip" if item.filename.endswith(".zip") else "application/gzip",
        filename=item.filename,
        content_disposition_type="attachment",
        # Release names include the version, so a published file never changes.
        headers={"Cache-Control": "public, max-age=86400, immutable", "X-Checksum-SHA256": item.sha256},
    )


def install(app: FastAPI) -> None:
    app.include_router(router)
    app.include_router(feedback.router)
    app.mount("/site", StaticFiles(directory=SITE), name="site")
