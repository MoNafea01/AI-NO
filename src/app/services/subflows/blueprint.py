"""What a subflow gives to the workflows that use it: the part of its canvas that is published.

A subflow is drawn like any workflow.  Its ``subflow_input`` and ``subflow_output`` nodes are its
ports, called what the user calls the nodes.  Published is what leads to a Subflow Output.
Everything else, such as the data connected to a Subflow Input, is there to try the subflow.
"""

from dataclasses import dataclass, field
from types import SimpleNamespace

from app.core import catalog
from app.core.catalog import SUBFLOW_INPUT as INPUT
from app.core.catalog import SUBFLOW_OUTPUT as OUTPUT
from app.core.ports import ref_node_id
from app.engine.connections import missing_inputs, output_kind, wrong_inputs


@dataclass
class Blueprint:
    nodes: list[dict]
    inputs: list[dict]  # {"id": its node, "name", "type": the kind it takes}
    outputs: list[dict]
    problems: list[str] = field(default_factory=list)  # why it cannot be published
    untested: list[str] = field(default_factory=list)  # what has no result since it changed
    left_out: list[str] = field(default_factory=list)


def title(node) -> str:
    return catalog.title(node.node_name, (node.gui_meta or {}).get("displayed_name"))


def _as_published(node) -> SimpleNamespace:
    """The node without what the version does not keep: whoever uses the subflow connects its inputs."""
    in_ports = (
        {} if node.node_name == INPUT else {k: r for k, r in (node.in_ports or {}).items() if r}
    )
    return SimpleNamespace(
        id=node.id,
        node_name=node.node_name,
        params=node.params or {},
        in_ports=in_ports,
        gui_meta=node.gui_meta or {},
        status=node.status,
    )


def _published(nodes: dict) -> list:
    """The nodes that lead to a Subflow Output, in their usual order."""
    found = set()
    queue = [n.id for n in nodes.values() if n.node_name == OUTPUT]
    while queue:
        node_id = queue.pop()
        if node_id in found or node_id not in nodes:
            continue
        found.add(node_id)
        queue += map(ref_node_id, nodes[node_id].in_ports.values())
    return [n for n in nodes.values() if n.id in found]


def _taken_as(node, published: list) -> set[str]:
    """The kinds that the nodes after a Subflow Input need."""
    ports = (
        catalog.input_port(user.node_name, key)
        for user in published
        for key, ref in user.in_ports.items()
        if ref_node_id(ref) == node.id
    )
    return {p["type"] for p in ports if p} - {"any"}


def _strictest(kinds: set[str]) -> str | None:
    """The kind that suits every port that wants one of these; None if none does."""
    return next((k for k in sorted(kinds) if all(k in catalog.accepts(o) for o in kinds)), None)


def _untested(published: list) -> list[str]:
    """What has not run since it, or something before it, changed."""
    waiting = {n.id for n in published if n.status != "completed"}
    before = 0
    while before != len(waiting):
        before = len(waiting)
        waiting |= {n.id for n in published if waiting & set(map(ref_node_id, n.in_ports.values()))}
    return [title(n) for n in published if n.id in waiting]


def _repeated(ports: list[dict], what: str) -> list[str]:
    names = [p["name"] for p in ports]
    return [
        f"{names.count(name)} {what} are called '{name}'. Give each its own name"
        for name in dict.fromkeys(names)
        if names.count(name) > 1
    ]


def blueprint(rows: list, project_id: str) -> Blueprint:
    """What publishing these nodes would give. It can ask the database about saved results."""
    nodes = {n.id: _as_published(n) for n in rows}
    published = _published(nodes)
    made = Blueprint(nodes=[], inputs=[], outputs=[])
    if not any(n.node_name == OUTPUT for n in published):
        made.problems.append("Add a Subflow Output, and connect what the subflow should give to it")

    kinds: dict[str, str] = {}
    for node in published:
        if node.node_name != INPUT:
            continue
        wanted = _taken_as(node, published)
        kinds[node.id] = _strictest(wanted) or "any"
        if wanted and kinds[node.id] == "any":
            made.problems.append(
                f"'{title(node)}' is used for different kinds: {', '.join(sorted(wanted))}. "
                "Use a Subflow Input for each".replace("_", " ")
            )
        made.inputs.append({"id": node.id, "name": title(node), "type": kinds[node.id]})

    for node in published:
        if node.node_name == INPUT:
            continue
        missing = missing_inputs(node.node_name, node.in_ports, node.params)
        if missing:
            made.problems.append(f"'{title(node)}' has nothing connected to {', '.join(missing)}")
        elif wrong := wrong_inputs(node, nodes, project_id):
            made.problems.append(wrong)
        if node.node_name == OUTPUT:
            source_id, _, port = str(node.in_ports.get("Value") or "").partition(":")
            source = nodes.get(source_id)
            kind = kinds.get(source_id) or (
                source and output_kind(project_id, source.node_name, source.params, port)
            )
            made.outputs.append({"id": node.id, "name": title(node), "type": kind or "any"})
    made.problems += _repeated(made.inputs, "Subflow Inputs") + _repeated(
        made.outputs, "Subflow Outputs"
    )

    made.nodes = [
        {
            "id": n.id,
            "node_name": n.node_name,
            "params": n.params,
            "in_ports": n.in_ports,
            "gui_meta": n.gui_meta,
        }
        for n in published
    ]
    made.untested = _untested(published)
    ids = {n.id for n in published}
    made.left_out = [title(n) for n in rows if n.id not in ids]
    return made


def _essence(nodes: list[dict]) -> dict:
    """What makes a version different: not where its nodes are on the canvas."""
    return {
        n["id"]: (n["node_name"], n["params"], n["in_ports"], n["gui_meta"].get("displayed_name"))
        for n in nodes
    }


def same(a: list[dict], b: list[dict]) -> bool:
    return _essence(a) == _essence(b)
