"""Keeping projects the same as on the server (local edition only)."""

from typing import Literal

from fastapi import APIRouter, HTTPException

from app.api.schemas.base import BaseSchema
from app.api.schemas.response import ComputeResponse
from app.core.ids import Id
from app.services.account import AccountError
from app.services.sync import SyncError, sync

sync_router = APIRouter(prefix="/sync", tags=["sync"])


class SyncedHere(BaseSchema):
    id: Id
    status: Literal["synced", "waiting", "changed", "deleted", "problem"]
    problem: str | None = None
    needed: bool  # a synced project uses it
    received: int  # how often it was changed from the server since AI-NO started


class OnServer(BaseSchema):
    id: Id
    name: str
    kind: str


class SyncResponse(BaseSchema):
    signed_in: bool
    error: str | None = None
    version: int
    projects: list[SyncedHere]
    elsewhere: list[OnServer]
    server_compute: ComputeResponse | None = None  # null until the server said it


class SyncSwitch(BaseSchema):
    on: bool


class SyncChoice(BaseSchema):
    keep: Literal["here", "server", "both"]


async def _change(change) -> dict:
    try:
        await change
    except (SyncError, AccountError) as e:
        raise HTTPException(e.status, str(e)) from None
    return await sync.state()


@sync_router.get("/", response_model=SyncResponse)
async def get_sync():
    return await sync.state()


@sync_router.post("/now", status_code=204)
async def sync_now() -> None:
    """The user came back to the window; other computers may have changed something."""
    sync.nudge()


@sync_router.put("/{project_id}", response_model=SyncResponse)
async def switch_sync(project_id: Id, body: SyncSwitch):
    return await _change(sync.switch(project_id, body.on))


@sync_router.post("/{project_id}/resolve", response_model=SyncResponse)
async def resolve_sync(project_id: Id, body: SyncChoice):
    """After a project was changed here and on the server: keep one of them, or both."""
    return await _change(sync.resolve(project_id, body.keep))
