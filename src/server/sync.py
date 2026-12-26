"""Projects that a user keeps on several computers: ``/api/v1/sync``."""

import hashlib
import json
import logging

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import Field, ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm.exc import StaleDataError

from app.api.schemas.base import BaseSchema
from app.api.schemas.response import ComputeResponse
from app.api.v1.endpoints._helpers import require_no_run
from app.api.v1.endpoints.projects import _owned_by, delete_project
from app.core.auth import get_current_user
from app.core.config import settings
from app.core.ids import Id
from app.db.sql.models.project import Project
from app.db.sql.models.workflow import Workflow
from app.db.sql.repositories.workflow import WorkflowRunRepository
from app.services.projects import store
from app.services.projects.design import Design, DesignError, fingerprint
from app.services.projects.store import ChangedError, DeletedError, OtherAccountError, Sent

from .compute import gpu_of_the_worker
from .models import ProjectFingerprint

logger = logging.getLogger(__name__)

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
    can_run: bool  # whether it runs workflows at all
    can_serve: bool  # whether inference flows can be published there


class SyncedDesign(BaseSchema):
    fingerprint: str
    design: dict  # a ``Design``


class PutDesign(BaseSchema):
    base: str | None = None
    design: Design


class SentProject(BaseSchema):
    id: Id
    base: str | None = None
    design: dict  # a ``Design``; checked apart, so that a wrong one does not stop the others


class SentProjects(BaseSchema):
    projects: list[SentProject] = Field(max_length=50)


class StoredProject(BaseSchema):
    id: Id
    status: int  # as if it had been sent alone, see ``put_synced``
    fingerprint: str | None = None
    detail: str | None = None


class Fingerprint(BaseSchema):
    fingerprint: str


def _changed(error: ChangedError) -> HTTPException:
    """412, as 409 is for a workflow that is running."""
    detail = {"message": str(error), "fingerprint": error.fingerprint}
    return HTTPException(status.HTTP_412_PRECONDITION_FAILED, detail)


# Another one when an update of AI-NO changes what a design is.
_FORMAT = hashlib.sha256(json.dumps(Design.model_json_schema()).encode()).hexdigest()[:8]


async def _fingerprints(db, user_id: str) -> list[SyncedProject]:
    """Of all projects of the user. Only those that were edited since the last time are read."""
    settled = await store.stamps(db, user_id, settled=True)
    async with db() as session:
        rows = await session.execute(
            select(Project.id, Project.kind, Project.name, ProjectFingerprint)
            .outerjoin(ProjectFingerprint, ProjectFingerprint.project_id == Project.id)
            .where(Project.user_id == user_id)
            .order_by(Project.id)
        )
        rows = rows.tuples().all()
        known, missing = {}, []
        for pid, _, _, row in rows:
            if row is not None and row.stamp == _FORMAT + settled.get(pid, ""):
                known[pid] = row.fingerprint
            else:
                missing.append(pid)
        if missing:
            read = await store.designs(db, user_id, *missing)
            for pid, _, _, row in rows:
                if pid in known or pid not in read:
                    continue
                known[pid] = fingerprint(read[pid])
                if pid not in settled:
                    continue
                if row is None:
                    row = ProjectFingerprint(project_id=pid)
                    session.add(row)
                row.stamp, row.fingerprint = _FORMAT + settled[pid], known[pid]
            try:
                await session.commit()
            except (IntegrityError, StaleDataError):  # another request did the same, or deleted it
                await session.rollback()
    return [
        SyncedProject(id=pid, kind=kind, name=name, fingerprint=known[pid])
        for pid, kind, name, _ in rows
        if pid in known
    ]


async def _find(request: Request, user: dict, project_id: str) -> SyncedDesign:
    db = request.app.state.db_client
    design = (await store.designs(db, user["id"], project_id)).get(project_id)
    if design is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Project not found")
    return SyncedDesign(fingerprint=fingerprint(design), design=design)


@sync_router.get("/projects", response_model=SyncState)
async def list_synced(
    request: Request,
    user: dict = Depends(get_current_user),
    compute: ComputeResponse = Depends(gpu_of_the_worker),
):
    """What is here, to compare with what a computer has."""
    db = request.app.state.db_client
    return {
        "projects": await _fingerprints(db, user["id"]),
        "deleted": await store.deleted_projects(db, user["id"]),
        "compute": compute,
        "can_run": settings.can_run,
        "can_serve": settings.can_serve,
    }


@sync_router.post("/projects", response_model=list[StoredProject])
async def put_many_synced(
    request: Request, body: SentProjects, user: dict = Depends(get_current_user)
):
    """Store several projects, each as :func:`put_synced` does. One that is refused is left out."""
    ids = [p.id for p in body.projects]
    if len(set(ids)) != len(ids):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "A project is there twice")
    db = request.app.state.db_client
    answers = {}
    for pid in await WorkflowRunRepository(db).projects_running(ids, user["id"]):
        answers[pid] = {"status": 409, "detail": "A workflow is running"}
    sent = []
    for project in body.projects:
        if project.id in answers:
            continue
        try:
            design = Design.model_validate(project.design)
            sent.append(Sent(project.id, design, project.base))
        except ValidationError as e:
            answers[project.id] = {
                "status": 422,
                "detail": e.errors()[0]["msg"].removeprefix("Value error, "),
            }
    for item, result in zip(sent, await store.put_designs(db, user["id"], sent), strict=True):
        if isinstance(result, str):
            answers[item.project_id] = {"status": 200, "fingerprint": result}
        elif isinstance(result, ChangedError):
            answers[item.project_id] = {
                "status": 412,
                "detail": str(result),
                "fingerprint": result.fingerprint,
            }
        elif isinstance(result, DeletedError):
            answers[item.project_id] = {"status": 410, "detail": "The project was deleted"}
        elif isinstance(result, OtherAccountError):
            answers[item.project_id] = {"status": 403, "detail": str(result)}
        else:
            answers[item.project_id] = {"status": 400, "detail": str(result)}
    return [{"id": pid, **answers[pid]} for pid in ids]


@sync_router.get("/projects/{project_id}", response_model=SyncedDesign)
async def get_synced(request: Request, project_id: Id, user: dict = Depends(get_current_user)):
    return await _find(request, user, project_id)


@sync_router.put("/projects/{project_id}", response_model=Fingerprint)
async def put_synced(
    request: Request, project_id: Id, body: PutDesign, user: dict = Depends(get_current_user)
):
    """Store a project as it is on a computer.

    ``base`` is the fingerprint that computer got last. 412: the project was changed since.
    410: it was deleted since; without ``base`` it is made again. 403: another account has it.
    """
    await require_no_run(request, Workflow.project_id == project_id, _owned_by(user["id"]))
    try:
        found = await store.put_design(
            request.app.state.db_client, user["id"], project_id, body.design, body.base
        )
    except OtherAccountError as e:
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(e)) from None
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
    return await store.stamps(request.app.state.db_client, user["id"])
