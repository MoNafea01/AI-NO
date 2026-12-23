"""Serves the built web UI (``src/web`` → ``app/web``) next to the API."""

import hashlib
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException

WEB_DIR = Path(__file__).resolve().parent.parent / "web"


class _HashedFiles(StaticFiles):
    """File names contain a hash of their content, so a browser may keep them for good."""

    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response


def has_web_ui() -> bool:
    return (WEB_DIR / "index.html").is_file()


def _page() -> HTMLResponse:
    """The page, with an ETag of its content.

    ``FileResponse`` makes one of the file's time and size. On Vercel every file has the same time, and two
    versions of the page often have the same size, so browsers would keep the old one.
    """
    content = (WEB_DIR / "index.html").read_bytes()
    etag = hashlib.sha256(content).hexdigest()[:32]
    return HTMLResponse(content, headers={"Cache-Control": "no-cache", "ETag": f'"{etag}"'})


def mount_web_ui(app: FastAPI) -> None:
    if not has_web_ui():
        return
    app.mount("/assets", _HashedFiles(directory=WEB_DIR / "assets"), name="assets")

    @app.get("/favicon.svg", include_in_schema=False)
    async def favicon():
        return FileResponse(WEB_DIR / "favicon.svg")

    @app.exception_handler(404)
    async def page_or_404(request: Request, exc: HTTPException):
        # The UI has its own addresses (/projects/...), which all open the same page.
        # A handler, unlike a catch-all route, leaves the API's 404 and 405 as they are.
        is_page = request.method in ("GET", "HEAD")
        if is_page and not request.url.path.startswith(("/api/", "/assets/")):
            return _page()
        return await http_exception_handler(request, exc)
