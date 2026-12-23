"""Projects that a user keeps on several computers: ``/api/v1/sync``."""

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from app.api.schemas.base import BaseSchema
from app.api.schemas.response import ComputeResponse
from app.api.v1.endpoints._helpers import require_no_run
from app.api.v1.endpoints.projects import _owned_by, delete_project
from app.core.auth import get_current_user
from app.core.ids import Id
from app.db.sql.models.workflow import Workflow
from app.services import project_sync
from app.services.project_sync import ChangedError, DeletedError, Design, DesignError

from .compute import gpu_of_the_worker

sync_router = APIRouter(prefix="/sync", tags=["sync"])


class SyncedProject(BaseSchema):
    id: Id
    kind: str
    name: str
    fingerprint: str


class SyncState(BaseSchema):
    projects: list[SyncedProject]
    deleted: list[Id]
    compute: ComputeResponse  # what runs of the server can use


class SyncedDesign(BaseSchema):
    fingerprint: str
    design: dict  # a ``Design``


class PutDesign(BaseSchema):
    base: str | None = None
    design: Design


class Fingerprint(BaseSchema):
    fingerprint: str


def _changed(error: ChangedError) -> HTTPException:
    """412, as 409 is for a workflow that is running."""
    detail = {"message": str(error), "fingerprint": error.fingerprint}
    return HTTPException(status.HTTP_412_PRECONDITION_FAILED, detail)


async def _find(request: Request, user: dict, project_id: str) -> SyncedDesign:
    db = request.app.state.db_client
    design = (await project_sync.designs(db, user["id"], project_id)).get(project_id)
    if design is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Project not found")
    return SyncedDesign(fingerprint=project_sync.fingerprint(design), design=design)


@sync_router.get("/projects", response_model=SyncState)
async def list_synced(
    request: Request,
    user: dict = Depends(get_current_user),
    compute: ComputeResponse = Depends(gpu_of_the_worker),
):
    """What is here, to compare with what a computer has."""
    db = request.app.state.db_client
    found = await project_sync.designs(db, user["id"])
    return {
        "projects": [
            {
                "id": project_id,
                "kind": design["kind"],
                "name": design["name"],
                "fingerprint": project_sync.fingerprint(design),
            }
            for project_id, design in found.items()
        ],
        "deleted": await project_sync.deleted_projects(db, user["id"]),
        "compute": compute,
    }


@sync_router.get("/projects/{project_id}", response_model=SyncedDesign)
async def get_synced(request: Request, project_id: Id, user: dict = Depends(get_current_user)):
    return await _find(request, user, project_id)


@sync_router.put("/projects/{project_id}", response_model=Fingerprint)
async def put_synced(
    request: Request, project_id: Id, body: PutDesign, user: dict = Depends(get_current_user)
):
    """Store a project as it is on a computer.

    ``base`` is the fingerprint that computer got last. 412: the project was changed since.
    410: it was deleted since; without ``base`` it is made again.
    """
    await require_no_run(request, Workflow.project_id == project_id, _owned_by(user["id"]))
    try:
        found = await project_sync.put_design(
            request.app.state.db_client, user["id"], project_id, body.design, body.base
        )
    except DesignError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from None
    except ChangedError as e:
        raise _changed(e) from None
    except DeletedError:
        raise HTTPException(status.HTTP_410_GONE, "The project was deleted") from None
    return {"fingerprint": found}


@sync_router.delete("/projects/{project_id}", status_code=204)
async def delete_synced(
    request: Request, project_id: Id, base: str, user: dict = Depends(get_current_user)
):
    """Delete a project that was deleted on a computer, unless it was changed here since."""
    try:
        found = await _find(request, user, project_id)
    except HTTPException:  # deleted already
        return Response(status_code=204)
    if found.fingerprint != base:
        raise _changed(ChangedError(found.fingerprint))
    await delete_project(request, project_id, None, user)
    return Response(status_code=204)


@sync_router.get("/changes", response_model=dict[Id, str])
async def list_changes(request: Request, user: dict = Depends(get_current_user)):
    """A text for each project that is another one after a change. Asked every few seconds."""
    return await project_sync.stamps(request.app.state.db_client, user["id"])
