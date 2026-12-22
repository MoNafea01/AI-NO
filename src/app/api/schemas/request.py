from typing import Annotated, Any, Literal

from pydantic import Field, field_validator, model_validator

from app.core.ids import Id

from .base import BaseSchema, EmailStr

# ── Node Schemas ──
# The side of the node its outputs are on; the inputs are always on the opposite side.
Direction = Literal["right", "down", "left", "up"]


# Keys of a node's ports. As an order it is the one the editor shows them in, and an empty list is the catalog's.
PortKeys = Annotated[list[str], Field(max_length=50)]


class NodeCreate(BaseSchema):
    node_name: str = Field(..., max_length=255)
    params: dict[str, Any] | None = None
    in_ports: dict[str, str] | None = None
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
    input_order: PortKeys | None = None
    output_order: PortKeys | None = None
    # The inputs whose cable is drawn as a marker at each end.
    marked_inputs: PortKeys | None = None
    message: str = "Done"


class NodeUpdate(BaseSchema):
    node_name: str | None = None
    params: dict[str, Any] | None = None
    in_ports: dict[str, str] | None = None
    selected_output: str | None = None
    location_x: float | None = None
    location_y: float | None = None
    displayed_name: str | None = None
    input_group: int | None = Field(None, ge=0)
    output_group: int | None = Field(None, ge=0)
    direction: Direction | None = None
    input_order: PortKeys | None = None
    output_order: PortKeys | None = None
    # The inputs whose cable is drawn as a marker at each end.
    marked_inputs: PortKeys | None = None
    message: str | None = None
    gui_meta: dict[str, Any] | None = None


class NodeEdit(NodeUpdate):
    id: Id


class SavedPlace(BaseSchema):
    """Where a saved node can be seen; the ids say which project and workflow are meant."""

    level: Literal["workflow", "project", "user"]
    project_id: Id | None = None
    workflow_id: Id | None = None


class SavedCopy(SavedPlace):
    name: str = Field(..., max_length=255)


class SavedCreate(SavedCopy):
    node: str
    description: str = ""
    # Put it in the place of what was saved by hand under this name, at this level.
    replace: bool = False


# ── Workflow Schemas ──
class WorkflowCreate(BaseSchema):
    name: str = Field(..., max_length=255)
    description: str = ""


class WorkflowUpdate(BaseSchema):
    name: str | None = Field(None, max_length=255)
    description: str | None = None
    # The saved version the canvas came from; null if none. Undoing a restore puts back the one before.
    current_version: int | None = None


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


class SubflowCreate(BaseSchema):
    name: str = Field(..., min_length=1, max_length=255)
    description: str = ""


class SubflowCopy(SubflowCreate):
    """What to copy: a published version, one saved in the history, or what is drawn now."""

    version: int | None = None
    snapshot_id: Id | None = None

    @model_validator(mode="after")
    def _one_source(self):
        if self.version is not None and self.snapshot_id is not None:
            raise ValueError("Choose a version or a snapshot_id, not both")
        return self


class SubflowPublish(BaseSchema):
    note: str = Field("", max_length=2000)
    # Publish it although part of it has not run since it changed.
    untested: bool = False


class SubflowUse(BaseSchema):
    version: int | None = None  # the latest
    location_x: float = 0
    location_y: float = 0


class SubflowNodes(BaseSchema):
    node_ids: list[Id] = Field(..., min_length=1)


class SubflowFromNodes(SubflowCreate, SubflowNodes):
    # Use the subflow in the place of the nodes.
    replace: bool = True


class ParamsReset(BaseSchema):
    params: list[str] = Field(..., min_length=1)


class SubflowUpdate(BaseSchema):
    version: int


class BulkProjectDelete(BaseSchema):
    ids: list[Id]


class ExportProjectRequest(BaseSchema):
    project_id: Id
    folder_path: str | None = ""
    file_name: str | None = ""


class ImportProjectRequest(BaseSchema):
    """Give either ``data`` (the exported JSON itself) or ``path`` (a server-side export)."""

    data: dict[str, Any] | None = None
    path: str | None = None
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
