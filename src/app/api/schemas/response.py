from datetime import datetime
from typing import Any

from app.core.ids import Id

from .base import BaseSchema

# ── Project ──


class ProjectResponse(BaseSchema):
    id: Id
    name: str
    description: str | None = ""
    model: str | None = None
    dataset: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class ProjectDetailResponse(ProjectResponse):
    content: list[Any] = []


# ── Workflow ──


class WorkflowResponse(BaseSchema):
    id: Id
    name: str
    description: str | None = ""
    project_id: Id
    current_version: int | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class WorkflowDetailResponse(WorkflowResponse):
    content: list[Any] = []


# ── Node ──


class NodeResponse(BaseSchema):
    id: Id
    node_name: str
    message: str = "Done"
    payload: Any | None = None
    params: dict[str, Any] | None = {}
    task: str = "general"
    type: str = "general"
    project_id: Id | None = None
    workflow_id: Id | None = None
    gui_meta: dict[str, Any] | None = {}
    in_ports: dict[str, str] | None = {}
    out_ports: dict[str, str] | None = {}
    status: str = "pending"
    created_at: datetime | None = None
    updated_at: datetime | None = None


class NodeResultResponse(BaseSchema):
    node_id: Id
    status: str
    message: str = ""
    error: str | None = None
    # True when ``outputs`` come from an earlier run than the node's current state.
    stale: bool = False
    outputs: list[dict[str, Any]] = []


class NodeTemplateResponse(BaseSchema):
    id: Id
    name: str
    description: str = ""
    node_name: str
    type: str
    params: dict[str, Any] = {}
    created_at: datetime | None = None
    updated_at: datetime | None = None


class SavedResponse(BaseSchema):
    """A file a Node Saver wrote: ``kind`` is ``data`` or ``model``."""

    path: str
    kind: str
    port_type: str | None = None  # the exact kind, such as "fitted_model"
    name: str
    node_name: str = ""
    saved_at: str | None = None


class FolderResponse(BaseSchema):
    """A folder of the computer the local edition runs on."""

    path: str
    parent: str | None = None
    folders: list[str] = []
    files: list[str] = []
    places: list[str] = []


# ── File ──


class FileResponse(BaseSchema):
    name: str
    size: int


class ComputeResponse(BaseSchema):
    """The GPU that training can use; otherwise why there is none, if that is known."""

    gpu: str | None = None
    reason: str | None = None


# ── Component ──


class ComponentResponse(BaseSchema):
    id: int
    displayed_name: str = ""
    description: str = ""
    order: int = 0
    category_name: str = ""
    name: str
    type: str = "general"  # the engine class that runs it
    family: str = "general"  # what kind of node it is, for the palette
    task: str = "general"
    params: Any | None = None
    inputs: list | None = None
    outputs: list | None = None


# ── Generic ──


class MessageResponse(BaseSchema):
    message: str
    data: Any | None = None


class TokenPairResponse(BaseSchema):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class RegisterResponse(BaseSchema):
    id: Id
    email: str
