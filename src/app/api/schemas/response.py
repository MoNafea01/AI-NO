from datetime import datetime
from typing import Any, Literal

from app.core.ids import Id

from .base import BaseSchema

# ── Project ──


class ProjectResponse(BaseSchema):
    id: Id
    kind: str = "project"  # or "subflow", or "inference"
    name: str
    description: str | None = ""
    created_at: datetime | None = None
    updated_at: datetime | None = None


class ProjectListItem(ProjectResponse):
    # What its nodes use, by the names shown to the user
    models: list[str] = []
    datasets: list[str] = []


class ProjectDetailResponse(ProjectResponse):
    content: list[Any] = []


# ── Subflow ──


class SubflowPort(BaseSchema):
    id: Id
    name: str
    type: str  # the kind it takes or gives, like a port of the catalog; "any" if unknown


class SubflowVersionResponse(BaseSchema):
    number: int
    note: str
    inputs: list[SubflowPort]
    outputs: list[SubflowPort]
    created_at: datetime


class SubflowVersionNodes(SubflowVersionResponse):
    nodes: list[dict[str, Any]]


class SubflowResponse(BaseSchema):
    id: Id  # also its project's
    name: str
    description: str | None = ""
    created_at: datetime | None = None
    version: SubflowVersionResponse | None = None  # the latest


class SubflowFromNodesResponse(SubflowResponse):
    node_id: Id | None  # its "subflow" node, if it took the place of the nodes


class FutureInput(BaseSchema):
    name: str
    source: str | None  # the node it comes from


class FutureOutput(FutureInput):
    used_by: list[str]  # the nodes outside that take it; none for a last result


class SubflowPortsResponse(BaseSchema):
    inputs: list[FutureInput]
    outputs: list[FutureOutput]


class CutConnection(BaseSchema):
    source: str
    target: str


class LostParams(BaseSchema):
    node: str
    params: list[str]


class SubflowUpdateResponse(BaseSchema):
    version: int  # the latest
    notes: list[SubflowVersionResponse]  # the versions after the one in use, newest first
    cut: list[CutConnection]  # connections that the latest has no place for
    lost: list[LostParams]  # changed here, in nodes that the latest does not have


class SubflowUseResponse(BaseSchema):
    node_id: Id
    version: int
    project_id: Id
    project: str
    workflow_id: Id
    workflow: str
    running: bool  # it cannot be updated until the run ends
    cut: list[CutConnection]  # what updating it would cut
    lost: list[LostParams]  # and the parameters changed there that would go


class SubflowsUpdatedResponse(BaseSchema):
    updated: int
    running: list[str]  # places left as they were


class SubflowDetailResponse(SubflowResponse):
    versions: list[SubflowVersionResponse]
    next_version: int  # the number that publishing gives
    changed: bool  # since the latest version
    problems: list[str]  # why it cannot be published
    untested: list[str]  # nodes that have not run since they changed
    # Nodes that do not lead to a Subflow Output, so they are not published.
    left_out: list[str]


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
    # In a subflow that is used here: its "subflow" node, and the node of the subflow it is a copy of.
    parent_id: Id | None = None
    origin_id: Id | None = None
    gui_meta: dict[str, Any] | None = {}
    in_ports: dict[str, str] | None = {}
    status: str = "pending"
    created_at: datetime | None = None
    updated_at: datetime | None = None


class NodesUpdated(BaseSchema):
    updated: list[Id]  # nodes that are gone are left out


class NodeResultResponse(BaseSchema):
    node_id: Id
    status: str
    message: str = ""
    error: str | None = None
    # True when ``outputs`` come from an earlier run than the node's current state.
    stale: bool = False
    seconds: float | None = None  # how long making it took, whichever run that was
    outputs: list[dict[str, Any]] = []


class RecentRun(BaseSchema):
    id: Id
    status: str
    project_id: Id
    project: str
    kind: str
    workflow_id: Id
    workflow: str
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    seconds: float | None
    to_run: int | None
    over: int  # how many of them are done, or will not run
    failed: int
    node: str | None  # that which runs now, or the first that failed
    progress: dict[str, Any] | None
    error: str | None
    scores: list[dict[str, Any]]  # see ``engine/outcome.py``


class RecentRunsResponse(BaseSchema):
    runs: list[RecentRun]
    now: datetime


class LeftOutNode(BaseSchema):
    name: str
    reason: str
    open: bool = False  # the draft has a cable to connect in its place


class EarlierFlow(BaseSchema):
    """An inference flow that was made from the same training."""

    id: Id
    name: str
    missing: list[str]  # what was trained and that flow does not have


class SampleImageResponse(BaseSchema):
    sample: str  # a JPEG in base64


class InferenceDraftResponse(BaseSchema):
    columns: list[str]
    takes_image: bool
    steps: list[str]
    trained: list[str]
    left_out: list[LeftOutNode]
    flows: list[EarlierFlow]
    # What would take rows of the training data to the server with it.
    keeps_rows: list[str] = []


class InferenceFlowResponse(ProjectResponse):
    version: int | None = None  # the latest
    running: bool | None = None  # its endpoint; null if it has none


class InferenceVersionResponse(BaseSchema):
    number: int
    note: str
    created_at: datetime
    columns: list[str]
    takes_image: bool
    trained: list[str]
    # With the examples there are now: ``total``, and ``right`` or ``off``.
    score: dict[str, Any] | None = None
    problem: str | None = None  # why it could not be tried with them
    untried: bool = False  # it has yet to be tried with some of them
    seen: int | None = None  # how many of them it was trained on; null if it is not known
    # The score without those that any version was trained on, if there are some.
    unseen: dict[str, Any] | None = None


class EndpointResponse(BaseSchema):
    name: str
    path: str
    running: bool
    version: int | None  # the one it was given last
    state: str  # of that version: "stopped", "loading", "ready" or "failed"
    problem: str | None = None  # why it failed
    columns: list[dict[str, Any]] = []  # what that version takes, [{name, type, shape?}]
    sample: list[Any] = []  # a value for each of them


class PublicResponse(BaseSchema):
    address: str | None  # of all public flows; what follows it is the path of each
    has_token: bool
    flows: dict[str, datetime]  # until when each is public


class EndpointKeyResponse(BaseSchema):
    key: str  # shown once


class InferencePublishResponse(InferenceVersionResponse):
    endpoint: EndpointResponse | None = None  # null on a server, where nothing answers yet
    key: str | None = None  # only with the first version


class InferenceCopyResponse(InferencePublishResponse):
    id: Id  # of the new flow


class PredictResponse(BaseSchema):
    predictions: list[dict[str, Any]]
    version: int


class EndpointCounts(BaseSchema):
    requests: int
    rows: int
    failed: int
    errors: dict[str, int]  # "wrong", "key", "stopped", "unavailable" or "other"
    usual_ms: float | None  # half of the answers were faster
    slow_ms: float | None  # 95 % were
    classes: dict[str, int]  # how many rows got each answer
    sure: float | None  # the mean of the highest probability
    mean: float | None  # these three are of answers that are numbers
    least: float | None
    most: float | None


class EndpointVersionCounts(EndpointCounts):
    number: int


class EndpointBar(EndpointCounts):
    start: datetime
    versions: list[int]  # that answered then


class EndpointTrained(BaseSchema):
    classes: dict[str, float]  # the part of the training rows that had each answer
    mean: float | None


class MonitoringResponse(BaseSchema):
    step: int  # the hours of one bar
    total: EndpointCounts
    trained: EndpointTrained | None  # null if it is not known
    versions: list[EndpointVersionCounts]
    bars: list[EndpointBar]


class ExampleResponse(BaseSchema):
    id: Id
    row: dict[str, Any] | None  # null for an image
    name: str | None
    answer: Any


class ExamplesAddedResponse(BaseSchema):
    added: int
    skipped: int  # without an answer, or images that cannot be read
    already: int  # among the examples
    left_out: int  # more than a flow can have


class ExampleAnswersResponse(BaseSchema):
    classes: list[str] | None  # null if the flow answers with numbers


class ExamplesTriedResponse(BaseSchema):
    """How the flow as it is now does with its examples, and the version in use."""

    problem: str | None = None  # why they could not be tried
    now: dict[str, Any] | None = None  # ``total``, and ``right`` or ``off``
    seen: int | None = None  # how many of them it was trained on; null if it is not known
    before: dict[str, Any] | None = (
        None  # the same with ``number`` and ``seen``, or its ``problem``
    )
    # Both scores in ``now`` and ``before``, without what one of them was trained on, if there is any.
    unseen: dict[str, Any] | None = None
    # By example: ``said``, ``right`` or ``off``, and the same of that version in ``before``
    # if neither was trained on it.
    answers: dict[str, dict[str, Any]] = {}


class InferenceCheckResponse(BaseSchema):
    """What publishing the flow as it is now would do and say."""

    next_version: int
    changed: bool  # since the latest version
    problems: list[str]
    warnings: list[str]
    tried: ExamplesTriedResponse | None  # null without examples


class TrainedResponse(BaseSchema):
    """A saved result that an inference flow can use."""

    id: Id | None  # null if it is only left in a version, which then has it at ``node``
    node: Id | None = None
    name: str
    node_name: str = ""
    port_type: str  # "fitted_model" or "fitted_preprocessor"
    versions: list[int] = []  # of the flow that asks, newest first
    here: bool = False  # whether it belongs to that flow
    project: str | None = None  # where it is kept; null if it is in all the user's projects
    path: str | None = None  # a full one is a file in a folder of the user's own
    saved_at: datetime | None = None
    used_in: list[dict[str, Any]] = []  # the versions of flows have copies, so they do not count


class SavedIdResponse(BaseSchema):
    id: Id


class SavedResponse(BaseSchema):
    """A result kept to be used again: ``kind`` is ``data`` or ``model``."""

    id: Id
    level: str  # "workflow", "project" or "user"
    name: str
    description: str = ""
    node_name: str = ""
    kind: str
    port_type: str | None = None  # the exact kind, such as "fitted_model"
    outputs: list[dict[str, str]] | None = None  # [{key, name, type}] of several kept together
    format: str = "joblib"  # "pth", "csv", "npz", "json", "joblib", or "zip" for several outputs
    path: str | None = None  # a full one is a file in a folder of the user's own
    saved_at: datetime | None = None
    updates: bool = False  # a Saver replaces it on every run
    used_in: list[dict[str, Any]] = []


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
    sha256: str | None = None  # only when asked for


class ComputeResponse(BaseSchema):
    """The GPU that training can use; otherwise why there is none, if that is known."""

    gpu: str | None = None
    reason: str | None = None


class AccountResponse(BaseSchema):
    """The account that the user's own computer is signed in to. Without an email: a guest."""

    server: str
    server_version: str | None = None  # null until it was asked
    email: str | None = None
    first_name: str | None = None  # null until its owner was asked
    last_name: str | None = None
    online: bool | None = None  # null for a guest, and while working offline
    offline: bool = False  # the user chose it
    notice: str | None = None


class RecoveryQuestionResponse(BaseSchema):
    question: str


class TorchState(BaseSchema):
    """The PyTorch that networks need, and the download of another one."""

    version: Literal["cpu", "gpu"] | None = None
    changeable: bool = False  # only in a copy from the installer
    installing: Literal["cpu", "gpu"] | None = None
    percent: int | None = None  # null while it is not known
    error: str | None = None


class UpdateState(BaseSchema):
    """The version in use, a newer one if there is, and its download."""

    current: str
    checking: bool = False
    latest: str | None = None
    notes: str = ""
    size: int | None = None
    percent: int | None = None  # null while nothing is being downloaded
    ready: bool = False
    error: str | None = None


class InstallationResponse(BaseSchema):
    can_quit: bool
    running: bool  # a workflow, which closing would stop
    torch: TorchState
    update: UpdateState


class TorchChoice(BaseSchema):
    version: Literal["cpu", "gpu"] | None  # null removes it


class DeviceChoice(BaseSchema):
    device: Literal["auto", "gpu", "cpu"]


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
    in_inference: bool = False  # whether an inference flow can have it


# ── Generic ──


class MessageResponse(BaseSchema):
    message: str
    data: Any | None = None
