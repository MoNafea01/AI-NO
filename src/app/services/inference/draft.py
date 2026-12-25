"""The first draft of an inference flow, made from a trained workflow.

It follows the data back from a predictor, or from what a fitter trained with, to where it was
loaded.  Of the way there it copies only what a request needs: a fitted model or preprocessor
becomes a Trained node with a copy of the result, and what loads the data becomes the Request.

Everything here is synchronous and can need PyTorch (``services/torch_process.py``), so results
are opened before anything is written.
"""

from dataclasses import dataclass, field

import numpy as np

from app.core import catalog
from app.core.ids import new_id
from app.core.ports import ref_node_id
from app.db.sql.models.node import Node
from app.db.sql.models.project import Project
from app.db.sql.models.workflow import Workflow
from app.engine.columns import columns_of
from app.engine.configs.ports import Input, resolve_output
from app.engine.dag import find_downstream
from app.engine.exceptions import ValidationError
from app.engine.repositories import saved
from app.engine.repositories.db import get_sync_session
from app.engine.repositories.execution import EnginePersistence

PREDICTOR, TRANSFORMER = "predictor", "preprocessor_transformer"
FITTERS = {"model_fitter": "Model", "nn_fitter": "model"}
# Where a draft can start: at what predicts, or at what was trained.
STARTS = (PREDICTOR, *FITTERS)

MODEL, PREPROCESSOR = "Fitted Model", "Fitted Preprocessor"
_KINDS = {MODEL: "fitted_model", PREPROCESSOR: "fitted_preprocessor"}
# Nodes that a request goes through too: the input for what was trained, and the one for data.
_STEPS = {
    PREDICTOR: (MODEL, "X"),
    "feature_extractor": (MODEL, "X"),
    TRANSFORMER: (PREPROCESSOR, "Data"),
}
_SPLIT, _FIT_TRANSFORM = "train_test_splitter", "fit_transform_preprocessor"
_PORTS = (catalog.SUBFLOW_INPUT, catalog.SUBFLOW_OUTPUT)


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


def _title(node) -> str:
    return catalog.title(node.node_name, (node.gui_meta or {}).get("displayed_name"))


class _Tracer:
    def __init__(self, nodes: list[Node]):
        self.nodes = {n.id: n for n in nodes}
        self.parents = {
            n.id: {ref_node_id(r) for r in (n.in_ports or {}).values() if r} for n in nodes
        }

    def _input(self, node: Node, key: str) -> str:
        if ref := (node.in_ports or {}).get(key):
            return ref
        name = (catalog.input_port(node.node_name, key) or {}).get("name") or key
        raise ValidationError([f"Connect {name.replace('_', ' ')} of {_title(node)} first"])

    def _source(self, ref: str) -> tuple[Node, str]:
        """The node that made this output, behind what only hands it on."""
        for _ in range(2 * len(self.nodes) + 1):
            node = self.nodes.get(ref_node_id(ref))
            if node is None:
                break
            key = ref.partition(":")[2]
            source = resolve_output(node.node_name, key, node.params)
            if node.node_name in _PORTS:
                ref = self._input(node, "Value")
            elif isinstance(source, Input):
                ref = self._input(node, source.key)
            else:
                return node, key
        raise ValidationError(["A connection leads nowhere. Connect it again"])

    def _require_ran(self, node: Node) -> None:
        """Its result must be what a run would give now."""
        behind = find_downstream(self.parents, [node.id])  # up to where it starts
        for other in self.nodes.values():
            # A subflow's ports only hand on, so a result does not depend on them.
            if other.id not in behind or other.node_name in _PORTS or other.status == "completed":
                continue
            raise ValidationError(
                [f"{_title(other)} has changed or has not run. Run the workflow first"]
            )

    def _trained(self, trace: Trace, ref: str, wanted: str) -> str:
        """Note a trained result; returns the output that holds it."""
        node, key = self._source(ref)
        found = f"{node.id}:{key}"
        if catalog.output_port(node.node_name, key, node.params) is None:
            raise ValidationError([f"{_title(node)} gives nothing that was trained"])
        self._require_ran(node)
        if found not in trace.trained:
            # A fitter is called after what it fitted.
            inside = {**FITTERS, "preprocessor_fitter": PREPROCESSOR, _FIT_TRANSFORM: PREPROCESSOR}
            name = _title(node)
            if node.node_name in inside:
                name = _title(self._source(self._input(node, inside[node.node_name]))[0])
                if name == catalog.title("model_compiler"):
                    name = "Neural network"
            taken, n = set(trace.trained.values()), 2
            unique = name[:240]
            while unique in taken:
                unique, n = f"{name[:240]} {n}", n + 1
            trace.trained[found] = unique
        trace.kinds[found] = _KINDS[wanted]
        return found

    def trace(self, start: Node) -> Trace:
        trace = Trace()
        steps: list[Step] = []
        used = {start.id}

        def add(node: Node, node_name: str, trained: str, wanted: str) -> None:
            kept = node.node_name == node_name
            title = _title(node) if kept else catalog.title(node_name)
            params = dict(node.params or {}) if kept else {}
            steps.append(Step(node_name, title, params, self._trained(trace, trained, wanted)))

        if start.node_name in FITTERS:
            add(start, PREDICTOR, f"{start.id}:fitted_model", MODEL)
            ref = self._input(start, "X")
        else:
            add(start, start.node_name, self._input(start, MODEL), MODEL)
            ref = self._input(start, "X")
        after = steps[-1].title
        for _ in range(len(self.nodes) + 1):
            node, key = self._source(ref)
            used.add(node.id)
            if node.node_name in _STEPS:
                wanted, data = _STEPS[node.node_name]
                add(node, node.node_name, self._input(node, wanted), wanted)
                ref, after = self._input(node, data), steps[-1].title
            elif node.node_name == _FIT_TRANSFORM and key == "transformed_data":
                add(node, TRANSFORMER, f"{node.id}:fitted_preprocessor", PREPROCESSOR)
                ref, after = self._input(node, "Data"), steps[-1].title
            elif node.node_name == _SPLIT and key in ("x_train", "x_test"):
                if all(left["id"] != node.id for left in trace.left_out):
                    trace.left_out.append(self._left(node, "Only training splits the data"))
                ref = self._input(node, "X")
            elif node.node_name in (catalog.DATA_LOADER, catalog.RESULT_LOADER):
                self._require_ran(node)
                trace.data = f"{node.id}:{key}"
                break
            else:
                reason = (
                    f"It cannot be used in an inference flow, so {after} is not connected to "
                    "the Request. Connect it if a request can do without this"
                )
                trace.left_out.append(self._left(node, reason) | {"open": True})
                break
        trace.steps = steps[::-1]
        used |= {ref_node_id(ref) for ref in trace.trained}
        behind = find_downstream(self.parents, list(used))
        trace.left_out += [
            self._left(node, "It does not lead to the answer")
            for node in self.nodes.values()
            if node.id not in behind
            and node.node_name not in (*_PORTS, catalog.SUBFLOW_FRAME)
            and not self._is_in(trace, node)
        ]
        return trace

    def _is_in(self, trace: Trace, node: Node) -> bool:
        """The draft from a fitter has steps of its own for what uses its result in the training."""
        if node.node_name not in _STEPS:
            return False
        try:
            source, key = self._source(self._input(node, _STEPS[node.node_name][0]))
        except ValidationError:
            return False
        return f"{source.id}:{key}" in trace.trained

    def _left(self, node: Node, reason: str) -> dict:
        return {"id": node.id, "name": _title(node), "reason": reason, "open": False}


def _traced(project_id: str, workflow_id: str, node_id: str) -> Trace:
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


def _request(project_id: str, ref: str | None) -> dict:
    """The params of the Request: the columns of this data, and one of its rows."""
    if ref is None:
        return {}
    table = np.asarray(EnginePersistence.load_output(ref, project_id))
    if table.ndim == 1:
        table = table.reshape(-1, 1)
    if table.ndim != 2:
        raise ValidationError(["An inference flow cannot take images yet, only tables"])
    if not len(table):
        raise ValidationError(["The data has no rows to take a sample from"])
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


def _flows_with(session, user_id: str, trained: dict[str, str]) -> list[dict]:
    """The user's inference flows that hold any of these results of the training, newest first."""
    rows = (
        session.query(Project, Node.params)
        .join(Node, Node.project_id == Project.id)
        .filter(
            Project.user_id == user_id,
            Project.kind == "inference",
            Node.node_name == catalog.TRAINED,
        )
        .order_by(Project.id.desc())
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
    trace = _traced(project_id, workflow_id, node_id)
    request = _request(project_id, trace.data)
    with get_sync_session() as session:
        flows = _flows_with(session, user_id, trace.trained)
    return {
        "columns": [c["name"] for c in request.get("columns", [])],
        "steps": [s.title for s in trace.steps],
        "trained": list(trace.trained.values()),
        "left_out": trace.left_out,
        "flows": flows,
    }


# ── Making and updating one ───────────────────────────────────────────


def _opened(project_id: str, refs) -> dict[str, tuple]:
    return {ref: saved.load_source(ref, project_id) for ref in refs}


def _discard(user_id: str, flow_id: str) -> None:
    files = saved.release(user_id, project_ids=[flow_id])
    with get_sync_session() as session:
        session.query(Project).filter_by(id=flow_id).delete()
        session.commit()
    saved.remove_files(files)


def create(
    user_id: str, project_id: str, workflow_id: str, node_id: str, name: str, description: str
) -> str:
    """A new inference flow with its own copies of what was trained; returns its id."""
    trace = _traced(project_id, workflow_id, node_id)
    request = _request(project_id, trace.data)
    results = _opened(project_id, trace.trained)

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
        kept = {
            ref: saved.save(
                project_id, ref, title, level="project", keep_in=flow_id,
                port_type=trace.kinds[ref], source=results[ref],
            )
            for ref, title in trace.trained.items()
        }  # fmt: skip
        with get_sync_session() as session:
            session.add_all(_drawn(trace, request, kept, flow_id, canvas_id))
            session.commit()
    except BaseException:
        _discard(user_id, flow_id)
        raise
    return flow_id


def _drawn(
    trace: Trace, request: dict, kept: dict[str, str], flow_id: str, canvas_id: str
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
        trained_key, data_key = _STEPS[step.node_name]
        in_ports = {trained_key: f"{holders[step.trained]}:result"}
        if data:
            in_ports[data_key] = data
        node_id = add(step.node_name, step.title, i * wide, 0, step.params, in_ports)
        data = f"{node_id}:{catalog.output_keys(step.node_name)[0]}"
    x = (len(trace.steps) + 1) * wide
    add(catalog.RESPONSE, catalog.title(catalog.RESPONSE), x, 40, {}, {"Value": data})
    return made


def update(user_id: str, project_id: str, workflow_id: str, node_id: str, flow_id: str) -> str:
    """Give a flow made before what the training has now. Its nodes and cables stay as they are."""
    trace = _traced(project_id, workflow_id, node_id)
    with get_sync_session() as session:
        nodes = session.query(Node).filter_by(project_id=flow_id, node_name=catalog.TRAINED).all()
        held = {(n.params or {}).get("source"): (n.params or {}).get("saved_id") for n in nodes}
        held = {ref: saved_id for ref, saved_id in held.items() if ref in trace.trained}
    if not held:
        raise ValidationError(["That flow does not use what was trained here"])
    results = _opened(project_id, held)
    kept = {}
    for ref, saved_id in held.items():
        # Another flow can use the same copy, and must not change with this one.
        name = saved.only_used_in(user_id, saved_id, flow_id)
        kept[ref] = saved.save(
            project_id, ref, name or saved.free_name(flow_id, trace.trained[ref]),
            level="project", keep_in=flow_id, port_type=trace.kinds[ref], source=results[ref],
            replace=bool(name),
        )  # fmt: skip
    with get_sync_session() as session:
        for node in session.query(Node).filter_by(project_id=flow_id, node_name=catalog.TRAINED):
            if (ref := (node.params or {}).get("source")) in kept:
                node.params = {**node.params, "saved_id": kept[ref]}
                node.status = "pending"
        session.commit()
    return flow_id
