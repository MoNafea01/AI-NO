"""Runs on the server, asked for from the user's computer: ``/api/v1/server`` (local edition only).

What follows the prefix is the same as here, so the page only puts it in front.
"""

import re
import tempfile
from typing import Annotated
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from starlette.background import BackgroundTask

from app.core.ids import Id
from app.core.ownership import require_project
from app.engine.repositories.saved import remove_files
from app.services.account import AccountError
from app.services.runs_there import FilesMissingError, runs_there
from app.services.sync import SyncError

from ...schemas.response import DeviceChoice

runs_there_router = APIRouter(prefix="/server", tags=["server"])

_ID = "[0-9a-f-]{36}"
# What the page needs for runs. Everything else of the server stays out of its reach.
_ALLOWED = re.compile(
    rf"GET workflows/{_ID}/{_ID}/(results|runs)|DELETE workflows/{_ID}/{_ID}/runs"
    rf"|GET workflows/runs/({_ID}|recent)|POST workflows/runs/{_ID}/cancel"
    r"|GET compute/device"
)


def _error(e: Exception) -> HTTPException:
    return HTTPException(e.status, str(e))


async def _ask(method: str, path: str, body=None) -> JSONResponse:
    try:
        status, answer = await runs_there.ask(method, path, body)
    except AccountError as e:
        raise _error(e) from None
    return JSONResponse(answer, status)


@runs_there_router.post("/workflows/{project_id}/{workflow_id}/run")
async def run_there(
    request: Request,
    project_id: Id,
    workflow_id: Id,
    changed_node_ids: list[Id] = [],
    send_files: bool = False,
    _project=Depends(require_project),
):
    """Run the workflow there as it is here.

    409 with ``files`` if the server does not have the data: ``send_files`` sends it.
    """
    try:
        status, answer = await runs_there.start(
            request.app.state.db_client, project_id, workflow_id, changed_node_ids, send_files
        )
    except FilesMissingError as e:
        raise HTTPException(409, {"message": str(e), "files": e.files}) from None
    except (SyncError, AccountError) as e:
        raise _error(e) from None
    return JSONResponse(answer, status)


@runs_there_router.get("/nodes/{node_id}/download", response_class=FileResponse)
async def download_from_there(node_id: Id, port: Annotated[list[str], Query()] = []):
    with tempfile.NamedTemporaryFile(prefix="aino-", delete=False) as file:
        after = BackgroundTask(remove_files, [file.name])
        try:
            path = f"/nodes/{node_id}/download?{urlencode({'port': port}, doseq=True)}"
            status, text = await runs_there.download(path, file)
        except AccountError as e:
            file.close()
            await after()
            raise _error(e) from None
    if status != 200:
        await after()
        raise HTTPException(status, text or "The server did not give this result")
    return FileResponse(file.name, headers={"Content-Disposition": text or ""}, background=after)


@runs_there_router.put("/compute/device", response_model=DeviceChoice)
async def choose_device_there(body: DeviceChoice):
    """What the networks of this account train on there, also when they are run on its own page."""
    return await _ask("PUT", "/compute/device", body.model_dump())


@runs_there_router.api_route("/{path:path}", methods=["GET", "POST", "DELETE"])
async def pass_on(request: Request, path: str):
    if not _ALLOWED.fullmatch(f"{request.method} {path}"):
        raise HTTPException(404, "Not Found")
    query = f"?{request.url.query}" if request.url.query else ""
    return await _ask(request.method, f"/{path}{query}")
