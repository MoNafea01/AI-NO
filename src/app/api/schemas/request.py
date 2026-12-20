from typing import Any, Literal

from pydantic import Field, field_validator

from app.core.ids import Id

from .base import BaseSchema, EmailStr, JSONOrId

# ── Component Schemas ──


class ComponentCreate(BaseSchema):
    id: int
    name: str = Field(..., max_length=255)
    displayed_name: str = ""
    description: str = ""
    order: int = 0
    category_id: int | None = None
    type: str = "general"
    task: str = "general"
    params: Any | None = None
    inputs: list | None = None
    outputs: list | None = None
    api_call: str = Field(..., max_length=100)


class ComponentUpdate(BaseSchema):
    displayed_name: str | None = None
    description: str | None = None
    order: int | None = None
    category_id: int | None = None
    name: str | None = None
    type: str | None = None
    task: str | None = None
    params: Any | None = None
    inputs: list | None = None
    outputs: list | None = None
    api_call: str | None = None


# ── Node Schemas ──
# The side of the node its outputs are on; the inputs are always on the opposite side.
Direction = Literal["right", "down", "left", "up"]


class NodeCreate(BaseSchema):
    node_name: str = Field(..., max_length=255)
    params: dict[str, Any] | None = None
    in_ports: dict[str, str] | None = None
    out_ports: dict[str, str] | None = None
    selected_output: str | None = None
    project_id: Id | None = None
    workflow_id: Id | None = None
    location_x: float = 0.0
    location_y: float = 0.0
    displayed_name: str | None = None
    # Which of the catalog's input / output groups the editor shows on the node.
    input_group: int | None = Field(None, ge=0)
    output_group: int | None = Field(None, ge=0)
    direction: Direction | None = None
    message: str = "Done"


class NodeUpdate(BaseSchema):
    node_name: str | None = None
    params: dict[str, Any] | None = None
    in_ports: dict[str, str] | None = None
    out_ports: dict[str, str] | None = None
    selected_output: str | None = None
    location_x: float | None = None
    location_y: float | None = None
    displayed_name: str | None = None
    input_group: int | None = Field(None, ge=0)
    output_group: int | None = Field(None, ge=0)
    direction: Direction | None = None
    message: str | None = None
    gui_meta: dict[str, Any] | None = None


class NodeSaveRequest(BaseSchema):
    node: JSONOrId
    params: dict[str, Any]
    project_id: Id | None = None
    workflow_id: Id | None = None


class NodeLoadRequest(BaseSchema):
    params: dict[str, Any]
    project_id: Id | None = None
    workflow_id: Id | None = None


class NodeTemplateSaveRequest(BaseSchema):
    node: JSONOrId
    params: dict[str, Any]
    project_id: Id | None = None
    workflow_id: Id | None = None


class NodeTemplateLoadRequest(BaseSchema):
    params: dict[str, Any] = {}
    project_id: Id | None = None
    workflow_id: Id | None = None


# ── Workflow Schemas ──
class WorkflowCreate(BaseSchema):
    name: str = Field(..., max_length=255)
    description: str = ""


class WorkflowUpdate(BaseSchema):
    name: str | None = Field(None, max_length=255)
    description: str | None = None


# ── Project Schemas ──
class ProjectCreate(BaseSchema):
    name: str = Field(..., max_length=255)
    description: str = ""
    model: str | None = None
    dataset: str | None = None


class ProjectUpdate(BaseSchema):
    name: str | None = Field(None, max_length=255)
    description: str | None = None
    model: str | None = None
    dataset: str | None = None


class BulkProjectDelete(BaseSchema):
    ids: list[Id]


class ExportProjectRequest(BaseSchema):
    project_id: Id
    folder_path: str | None = ""
    format: str | None = Field("json", pattern="^(json|ainoprj)$")
    file_name: str | None = ""
    password: str | None = ""


class ImportProjectRequest(BaseSchema):
    """Give either ``data`` (the exported JSON itself) or ``path`` (a server-side export)."""

    data: dict[str, Any] | list[Any] | None = None
    path: str | None = None
    format: str = Field("auto", pattern="^(auto|json|ainoprj)$")
    password: str | None = ""
    name: str | None = ""
    description: str | None = ""
    project_id: Id | None = None


class RegisterRequest(BaseSchema):
    email: EmailStr
    password: str = Field(..., min_length=8)

    @field_validator("password")
    @classmethod
    def _fits_bcrypt(cls, value: str) -> str:
        if len(value.encode("utf-8")) > 72:
            raise ValueError("Password must be at most 72 bytes")
        return value


class RefreshRequest(BaseSchema):
    refresh_token: str
