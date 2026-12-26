"""The first draft of an inference flow, made from a trained workflow.

It follows the data back from a predictor, or from what a fitter trained with, to where it was
loaded.  Of the way there it copies only what a request needs: a fitted model or preprocessor
becomes a Trained node with a copy of the result, and what loads the data becomes the Request.

Everything here is synchronous and can need PyTorch (``services/torch_process.py``), so results
are opened before anything is written.
"""

from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np

from app.core import catalog
from app.core.ids import new_id
from app.core.ports import ref_node_id
from app.db.sql.models.node import Node
from app.db.sql.models.project import Project
from app.db.sql.models.saved_node import SavedNode
from app.db.sql.models.workflow import Workflow
from app.engine.columns import columns_of
from app.engine.exceptions import ValidationError
from app.engine.images import sample_of_pixels
from app.engine.lineage import (
    FIT_TRANSFORM,
    MODEL,
    PORTS,
    PREDICTOR,
    PREPROCESSOR,
    STEPS,
    TRANSFORMER,
    Graph,
    name_of,
    title,
)
from app.engine.other.inference import IMAGE, takes_image
from app.engine.repositories import saved
from app.engine.repositories.db import get_sync_session
from app.engine.repositories.execution import EnginePersistence

FITTERS = ("model_fitter", "nn_fitter")
# Where a draft can start: at what predicts, or at what was trained.
STARTS = (PREDICTOR, *FITTERS)
_KINDS = {MODEL: "fitted_model", PREPROCESSOR: "fitted_preprocessor"}


@dataclass
class Step:
    """A node of the draft that works with the data."""

    node_name: str
    title: str
    params: dict
    trained: str  # the output in the training that it uses


@dataclass
class Trace:
    """What the draft is made of, from the request to the answer."""

    steps: list[Step] = field(default_factory=list)
    trained: dict[str, str] = field(default_factory=dict)  # output in the training -> its name
    kinds: dict[str, str] = field(default_factory=dict)  # and its kind, such as "fitted_model"
    data: str | None = None  # the output that a request stands for; None if it was not reached
    left_out: list[dict] = field(default_factory=list)
    has_network: bool = False


class _Tracer:
    def __init__(self, nodes: list[Node]):
        self.graph = Graph(nodes)

    def _require_ran(self, node: Node) -> None:
        """Its result must be what a run would give now."""
        if other := self.graph.not_run(node):
            raise ValidationError(
                [f"{title(other)} has changed or has not run. Run the workflow first"]
            )

    def _trained(self, trace: Trace, ref: str, wanted: str) -> str:
        """Note a trained result; returns the output that holds it."""
        node, key = self.graph.source(ref)
        found = f"{node.id}:{key}"
        if catalog.output_port(node.node_name, key, node.params) is None:
            raise ValidationError([f"{title(node)} gives nothing that was trained"])
        self._require_ran(node)
        if found not in trace.trained:
            name = name_of(self.graph, node)[:240]
            taken, n = set(trace.trained.values()), 2
            unique = name
            while unique in taken:
                unique, n = f"{name} {n}", n + 1
            trace.trained[found] = unique
            trace.has_network |= node.node_name == "nn_fitter"
        trace.kinds[found] = _KINDS[wanted]
        return found

    def trace(self, start: Node) -> Trace:
        trace = Trace()
        steps: list[Step] = []
        used = {start.id}

        def add(node: Node, node_name: str, trained: str) -> None:
            kept = node.node_name == node_name
            name = title(node) if kept else catalog.title(node_name)
            params = dict(node.params or {}) if kept else {}
            wanted = STEPS[node_name][0]
            steps.append(Step(node_name, name, params, self._trained(trace, trained, wanted)))

        if start.node_name in FITTERS:
            add(start, PREDICTOR, f"{start.id}:fitted_model")
            ref = self.graph.input(start, "X")
        else:
            ref = f"{start.id}:predictions"
        for passed in self.graph.back(ref):
            node = passed.node
            used.add(node.id)
            if passed.what == "step":
                step = TRANSFORMER if node.node_name == FIT_TRANSFORM else node.node_name
                add(node, step, passed.trained)
            elif passed.what == "split":
                if all(left["id"] != node.id for left in trace.left_out):
                    trace.left_out.append(self._left(node, "Only training splits the data"))
            elif passed.what == "start":
                self._require_ran(node)
                trace.data = passed.ref
            else:
                reason = (
                    f"It cannot be used in an inference flow, so {steps[-1].title} is not "
                    "connected to the Request. Connect it if a request can do without this"
                )
                trace.left_out.append(self._left(node, reason) | {"open": True})
        trace.steps = steps[::-1]
        used |= {ref_node_id(ref) for ref in trace.trained}
        behind = self.graph.behind(used)
        trace.left_out += [
            self._left(node, "It does not lead to the answer")
            for node in self.graph.nodes.values()
            if node.id not in behind
            and node.node_name not in (*PORTS, catalog.SUBFLOW_FRAME)
            and not self._is_in(trace, node)
        ]
        return trace

    def _is_in(self, trace: Trace, node: Node) -> bool:
        """The draft from a fitter has steps of its own for what uses its result in the training."""
        if node.node_name not in STEPS:
            return False
        try:
            source, key = self.graph.source(self.graph.input(node, STEPS[node.node_name][0]))
        except ValidationError:
            return False
        return f"{source.id}:{key}" in trace.trained

    def _left(self, node: Node, reason: str) -> dict:
        return {"id": node.id, "name": title(node), "reason": reason, "open": False}


def traced(project_id: str, workflow_id: str, node_id: str) -> Trace:
    with get_sync_session() as session:
        rows = session.query(Node).filter_by(project_id=project_id, workflow_id=workflow_id)
        nodes = rows.order_by(Node.id).all()
    start = next((n for n in nodes if n.id == node_id), None)
    if start is None or start.node_name not in STARTS:
        raise ValidationError(["Choose a Model Predictor or the node that trained a model"])
    return _Tracer(nodes).trace(start)


# ── The request ───────────────────────────────────────────────────────


def _is_missing(value) -> bool:
    return value is None or value != value


def _image_request(images: np.ndarray) -> dict:
    """The same for images, as the Data Loader gives them."""
    height, width, channels = images.shape[1:]
    if channels not in (1, 3) or not (8 <= height <= 1024 and 8 <= width <= 1024):
        raise ValidationError(["A request cannot have images of this shape"])
    if images.dtype.kind != "f" or images.min() < 0 or images.max() > 1:
        raise ValidationError(
            ["The values of these images are not from 0 to 1, so a request cannot give the same"]
        )
    column = {"name": "image", "type": IMAGE, "shape": [height, width, channels]}
    return {"columns": [column], "sample": [sample_of_pixels(images[0])]}


def request_of(project_id: str, ref: str | None) -> dict:
    """The params of the Request: the columns of this data, and one of its rows."""
    if ref is None:
        return {}
    table = np.asarray(EnginePersistence.load_output(ref, project_id))
    if table.ndim == 1:
        table = table.reshape(-1, 1)
    if not len(table):
        raise ValidationError(["The data has no rows to take a sample from"])
    if table.ndim == 4:
        return _image_request(table)
    if table.ndim != 2:
        raise ValidationError(["An inference flow can only take tables and images"])
    count = table.shape[1]
    names = columns_of(ref, project_id) or []
    if len(names) != count or len(set(names)) != count or not all(n.strip() for n in names):
        names = [f"column {i}" for i in range(1, count + 1)]

    def is_number(column) -> bool:
        if table.dtype != object:
            return table.dtype.kind in "biuf"
        return all(_is_missing(v) or isinstance(v, int | float | np.number) for v in column)

    kinds = ["number" if is_number(table[:, i]) else "text" for i in range(count)]
    # A row without a missing value says more about the columns.
    row = next((r for r in table if not any(map(_is_missing, r))), table[0])
    sample = []
    for value, kind in zip(row, kinds, strict=True):
        if _is_missing(value):
            sample.append(None)
        elif kind == "text":
            sample.append(str(value))
        else:
            sample.append(int(value) if float(value).is_integer() else float(value))
    columns = [{"name": n, "type": k} for n, k in zip(names, kinds, strict=True)]
    return {"columns": columns, "sample": sample}


# ── The flows made before ─────────────────────────────────────────────


def flows_with(user_id: str, trained: dict[str, str]) -> list[dict]:
    """The user's inference flows that hold any of these results of the training, newest first."""
    with get_sync_session() as session:
        rows = (
            session.query(Project, Node.params)
            .join(Node, Node.project_id == Project.id)
            .filter(
                Project.user_id == user_id,
                Project.kind == "inference",
                Node.node_name == catalog.TRAINED,
            )
            .order_by(Project.id.desc())
            .all()
        )
    held: dict[str, set[str]] = {}
    names = {}
    for flow, params in rows:
        names[flow.id] = flow.name
        held.setdefault(flow.id, set()).add((params or {}).get("source"))
    return [
        {
            "id": flow_id,
            "name": names[flow_id],
            # Trained now, but not in that flow: updating it does not add nodes.
            "missing": [name for ref, name in trained.items() if ref not in sources],
        }
        for flow_id, sources in held.items()
        if sources & trained.keys()
    ]


def preview(user_id: str, project_id: str, workflow_id: str, node_id: str) -> dict:
    """What a draft would have, and what it would leave out. Changes nothing."""
    trace = traced(project_id, workflow_id, node_id)
    request = request_of(project_id, trace.data)
    return shown(trace, request) | {"flows": flows_with(user_id, trace.trained)}


def shown(trace: Trace, request: dict) -> dict:
    """What the user is told of a draft, but for the flows made before."""
    return {
        "columns": [c["name"] for c in request.get("columns", [])],
        "takes_image": takes_image(request.get("columns", [])),
        "steps": [s.title for s in trace.steps],
        "trained": list(trace.trained.values()),
        "left_out": trace.left_out,
        "has_network": trace.has_network,
    }


# ── Making and updating one ───────────────────────────────────────────


def opened(project_id: str, refs) -> dict[str, tuple]:
    return {ref: saved.load_source(ref, project_id) for ref in refs}


def discard(user_id: str, flow_id: str) -> None:
    files = saved.release(user_id, project_ids=[flow_id])
    with get_sync_session() as session:
        session.query(Project).filter_by(id=flow_id).delete()
        session.commit()
    saved.remove_files(files)


def create(
    user_id: str, project_id: str, workflow_id: str, node_id: str, name: str, description: str
) -> str:
    """A new inference flow with its own copies of what was trained; returns its id."""
    trace = traced(project_id, workflow_id, node_id)
    request = request_of(project_id, trace.data)
    results = opened(project_id, trace.trained)

    def keep(flow_id: str, ref: str, title: str) -> str:
        return saved.save(
            project_id, ref, title, level="project", keep_in=flow_id,
            port_type=trace.kinds[ref], source=results[ref],
        )  # fmt: skip

    return make(user_id, trace, request, keep, name, description)


def make(
    user_id: str,
    trace: Trace,
    request: dict,
    keep: Callable[[str, str, str], str],
    name: str,
    description: str,
) -> str:
    """The flow of a draft; ``keep(flow_id, ref, title)`` saves what was trained in it."""
    flow_id, canvas_id = new_id(), new_id()
    with get_sync_session() as session:
        session.add(
            Project(
                id=flow_id, user_id=user_id, name=name, description=description, kind="inference"
            )
        )
        session.flush()
        session.add(Workflow(id=canvas_id, project_id=flow_id, name="Inference"))
        session.commit()
    try:
        kept = {ref: keep(flow_id, ref, title) for ref, title in trace.trained.items()}
        with get_sync_session() as session:
            names = saved.class_names(_model(session, trace, kept))
            session.add_all(drawn(trace, request, kept, names, flow_id, canvas_id))
            session.commit()
    except BaseException:
        discard(user_id, flow_id)
        raise
    return flow_id


def _asks_for(request: dict, known: dict) -> dict:
    """The params of the Request of a flow, changed if the training now takes another form of data."""
    new, old = request.get("columns") or [], known.get("columns") or []
    if takes_image(new) and takes_image(old):
        # Another size. Any image can be resized to it, so the sample stays.
        sample = known["sample"] if any(known.get("sample") or []) else request["sample"]
        return {**known, "columns": [{**old[0], "shape": new[0]["shape"]}], "sample": sample}
    # The names can be the user's own, so they stay while the columns are of the same kinds.
    if not new or [c["type"] for c in new] == [c.get("type") for c in old]:
        return known
    return {**known, **request}


def _model(session, trace: Trace, kept: dict[str, str]) -> SavedNode | None:
    """The copy of the model that gives the answer."""
    ref = trace.steps[-1].trained if trace.steps[-1].node_name == PREDICTOR else None
    return session.get(SavedNode, kept[ref]) if ref in kept else None


def drawn(
    trace: Trace,
    request: dict,
    kept: dict[str, str],
    names: dict[str, str],
    flow_id: str,
    canvas_id: str,
) -> list[Node]:
    """The nodes in a row from the Request to the Response, with what was trained above them."""
    made: list[Node] = []

    def add(node_name: str, title: str, x: int, y: int, params: dict, in_ports: dict) -> str:
        node = Node(
            id=new_id(),
            project_id=flow_id,
            workflow_id=canvas_id,
            node_name=node_name,
            params=params,
            gui_meta={"displayed_name": title, "location_x": x, "location_y": y},
            in_ports=in_ports,
            status="pending",
        )
        made.append(node)
        return node.id

    wide = 300
    start = add(catalog.REQUEST, catalog.title(catalog.REQUEST), 0, 40, request, {})
    data = f"{start}:rows" if trace.data else None
    holders: dict[str, str] = {}
    for i, step in enumerate(trace.steps, start=1):
        if step.trained not in holders:
            holders[step.trained] = add(
                catalog.TRAINED,
                trace.trained[step.trained],
                (i - 1) * wide,
                -180,
                {"saved_id": kept[step.trained], "source": step.trained},
                {},
            )
        trained_key, data_key = STEPS[step.node_name]
        in_ports = {trained_key: f"{holders[step.trained]}:result"}
        if data:
            in_ports[data_key] = data
        node_id = add(step.node_name, step.title, i * wide, 0, step.params, in_ports)
        data = f"{node_id}:{catalog.output_keys(step.node_name)[0]}"
    x = (len(trace.steps) + 1) * wide
    add(
        catalog.RESPONSE,
        catalog.title(catalog.RESPONSE),
        x,
        40,
        {"names": names} if names else {},
        {"Value": data},
    )
    return made


def update(user_id: str, project_id: str, workflow_id: str, node_id: str, flow_id: str) -> str:
    """Give a flow made before what the training has now. Its nodes and cables stay as they are."""
    trace = traced(project_id, workflow_id, node_id)
    request = request_of(project_id, trace.data)
    held = held_by(flow_id, trace)
    results = opened(project_id, held)

    def keep(ref: str, name: str, replace: bool) -> str:
        return saved.save(
            project_id, ref, name, level="project", keep_in=flow_id,
            port_type=trace.kinds[ref], source=results[ref], replace=replace,
        )  # fmt: skip

    return renew(user_id, flow_id, trace, request, held, keep)


def held_by(flow_id: str, trace: Trace) -> dict[str, str]:
    """What the flow has of what was trained now: the saved result by the output it was."""
    with get_sync_session() as session:
        nodes = session.query(Node).filter_by(project_id=flow_id, node_name=catalog.TRAINED).all()
        held = {(n.params or {}).get("source"): (n.params or {}).get("saved_id") for n in nodes}
        held = {ref: saved_id for ref, saved_id in held.items() if ref in trace.trained}
    if not held:
        raise ValidationError(["That flow does not use what was trained here"])
    return held


def renew(
    user_id: str,
    flow_id: str,
    trace: Trace,
    request: dict,
    held: dict[str, str],
    keep: Callable[[str, str, bool], str],
) -> str:
    """Put what is trained now in place of what is ``held``; ``keep(ref, name, replace)`` saves it."""
    with get_sync_session() as session:
        before = saved.class_names(_model(session, trace, held))
    kept = {}
    for ref, saved_id in held.items():
        # Another flow can use the same copy, and must not change with this one.
        name = saved.only_used_in(user_id, saved_id, flow_id)
        kept[ref] = keep(ref, name or saved.free_name(flow_id, trace.trained[ref]), bool(name))
    with get_sync_session() as session:
        for node in session.query(Node).filter_by(project_id=flow_id, node_name=catalog.TRAINED):
            if (ref := (node.params or {}).get("source")) in kept:
                node.params = {**node.params, "saved_id": kept[ref]}
                node.status = "pending"
        for node in session.query(Node).filter_by(project_id=flow_id, node_name=catalog.REQUEST):
            if (asked := _asks_for(request, node.params or {})) != (node.params or {}):
                node.params = asked
                node.status = "pending"
        names = saved.class_names(_model(session, trace, kept))
        for node in session.query(Node).filter_by(project_id=flow_id, node_name=catalog.RESPONSE):
            given = (node.params or {}).get("names") or {}
            # What the user called a class stays, unless its number now stands for another one.
            stays = {
                c: name
                for c, name in given.items()
                if name and (not names or not before or before.get(c) == names.get(c))
            }
            if (called := {**names, **stays}) != given and called:
                node.params = {**(node.params or {}), "names": called}
                node.status = "pending"
        session.commit()
    return flow_id
