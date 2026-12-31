from typing import Annotated, Any, Literal

from pydantic import AfterValidator, Field, SecretStr, model_validator

from app.core.ids import Id

from .base import BaseSchema


# ── Account ──
class SignIn(BaseSchema):
    email: str = Field(..., min_length=3, max_length=255)
    password: SecretStr = Field(..., min_length=1, max_length=200)


class WorkOffline(BaseSchema):
    on: bool


class AccountName(BaseSchema):
    first_name: str = Field(..., min_length=1, max_length=50)
    last_name: str | None = Field(None, max_length=50)


class SignUp(SignIn, AccountName):
    recovery_question: str = Field(..., max_length=200)
    recovery_answer: SecretStr = Field(..., max_length=200)


class ChangePassword(BaseSchema):
    current_password: SecretStr = Field(..., min_length=1, max_length=200)
    password: SecretStr = Field(..., min_length=1, max_length=200)


class ChangeRecovery(BaseSchema):
    current_password: SecretStr = Field(..., min_length=1, max_length=200)
    recovery_question: str = Field(..., max_length=200)
    recovery_answer: SecretStr = Field(..., max_length=200)


class AccountEmail(BaseSchema):
    email: str = Field(..., min_length=3, max_length=255)


class ResetPassword(SignIn):
    answer: SecretStr = Field(..., max_length=200)


# ── Node Schemas ──
# The side of the node its outputs are on; the inputs are always on the opposite side.
Direction = Literal["right", "down", "left", "up"]


# Keys of a node's ports. As an order it is the one the editor shows them in, and an empty list is the catalog's.
PortKeys = Annotated[list[str], Field(max_length=50)]

# Where a node is on the canvas, whose edge is as far as in the editor (``graph.ts``).
Place = Annotated[
    float, Field(allow_inf_nan=False), AfterValidator(lambda v: max(-10_000.0, min(10_000.0, v)))
]


class NodeCreate(BaseSchema):
    node_name: str = Field(..., max_length=255)
    params: dict[str, Any] | None = None
    in_ports: dict[str, str] | None = None
    selected_output: str | None = None
    project_id: Id | None = None
    workflow_id: Id | None = None
    location_x: Place = 0.0
    location_y: Place = 0.0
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
    location_x: Place | None = None
    location_y: Place | None = None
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
    """Where a saved result can be seen; the ids say which project and workflow are meant."""

    level: Literal["workflow", "project", "user"]
    project_id: Id | None = None
    workflow_id: Id | None = None


class SavedCopy(SavedPlace):
    name: str = Field(..., max_length=255)


class SavedCreate(SavedCopy):
    node: str  # "node_id", or "node_id:key of an output"
    ports: list[str] = Field([], max_length=20)  # several outputs of the node, kept together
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


class ProjectUpdate(BaseSchema):
    name: str | None = Field(None, max_length=255)
    description: str | None = None


class SubflowCreate(BaseSchema):
    name: str = Field(..., min_length=1, max_length=255)
    description: str = ""


class InferenceCreate(SubflowCreate):
    pass


class InferenceSource(BaseSchema):
    """The Model Predictor of a training workflow, or the node that trained its model."""

    node_id: Id


class InferenceFromTraining(InferenceCreate, InferenceSource):
    pass


class InferenceUpdate(InferenceSource):
    flow_id: Id


class InferencePublish(BaseSchema):
    note: str = Field("", max_length=2000)
    # Publish it although it does not prepare the data as the training did.
    anyway: bool = False


class EndpointUpdate(BaseSchema):
    name: str | None = Field(None, pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$", max_length=60)
    running: bool | None = None
    version: int | None = None  # the number of the one that answers


class MakePublic(BaseSchema):
    token: SecretStr | None = Field(None, max_length=200)  # of ngrok; without it the one kept


class PredictRequest(BaseSchema):
    # Each is {column: value}, or a list of values in the order of the columns.
    rows: list[Any]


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
    location_x: Place = 0
    location_y: Place = 0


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
