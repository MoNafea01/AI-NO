"""What is wrong with a node's connections, said before it runs.

``missing_inputs``: the inputs a node cannot run without.

Run without them, these nodes would fail deep inside the engine with a message about
``None``; the runner stops them first and says what to connect.  Only nodes that use
every input are checked: the others take part of their inputs, or give their own,
clearer message (a joiner's two or four parts, a network that must start with an Input).

``wrong_inputs``: connections of the wrong kind, such as an imputer in place of a model.  The
editor does not let the user make them, but an import or the API can.
"""

from app.core import catalog
from app.engine.repositories import saved

_PORTS = (catalog.SUBFLOW_INPUT, catalog.SUBFLOW_OUTPUT)

# Engine classes that need all their inputs.
_CHECKED = {
    "fit_model", "predict", "evaluate", "fit_preprocessor", "transform", "fit_transform",
    "compile", "fit_net", "extract_features", "subflow_input", "subflow_output",
}  # fmt: skip
# Older names the engine still reads.
_ALSO = {"model": ("nn_model",)}


def _inputs(node_name: str) -> tuple[str, list[dict]]:
    for items in catalog.raw().values():
        for item in items:
            if item["name"] == node_name:
                groups = item.get("inputs") or []
                return item.get("type", ""), groups[0]["ports"] if groups else []
    return "", []


def missing_inputs(node_name: str, in_ports: dict | None, params: dict | None) -> list[str]:
    """The names of the inputs to connect before ``node_name`` can run; empty when none."""
    kind, ports = _inputs(node_name)
    if kind not in _CHECKED:
        return []
    connected = {key for key, ref in (in_ports or {}).items() if ref}
    # A model or preprocessor can also be read from a saved file named in the parameters.
    from_file = any(key.endswith("_path") and value for key, value in (params or {}).items())
    missing = []
    for port in ports:
        key = port.get("key", port["name"])
        if key in connected or any(alias in connected for alias in _ALSO.get(key, ())):
            continue
        if port["type"] != "data" and from_file:
            continue
        missing.append(port["name"].replace("_", " "))
    return missing


_NEEDS = {
    "data": "data",
    "model": "a model",
    "fitted_model": "a trained model",
    "preprocessor": "a preprocessor",
    "fitted_preprocessor": "a fitted preprocessor",
    "layer": "a network layer",
    "network": "a neural network",
    "node": "a node",
}
_GIVES = {**_NEEDS, "model": "an untrained model", "network": "an untrained network"}


def output_kind(project_id: str, node_name: str, params: dict | None, port: str) -> str | None:
    """What an output gives; None if the catalog has no such output.

    A loader gives what was saved, or just "node" when that was not recorded.
    """
    found = catalog.output_port(node_name, port)
    if found and node_name == "node_loader" and found["type"] == "node":
        return saved.port_type(project_id, params) or "node"
    return found and found["type"]


def given_kind(ref: str, nodes: dict, project_id: str) -> tuple[str | None, object]:
    """What arrives from ``ref``, and the node that gives it.

    Looks through the inputs and outputs of subflows, which hand on what they got.
    """
    source_id, _, port = str(ref or "").partition(":")
    source = nodes.get(source_id)
    seen = set()
    while source is not None and source.node_name in _PORTS and source.id not in seen:
        seen.add(source.id)
        before, _, port = str((source.in_ports or {}).get("Value") or "").partition(":")
        source = nodes.get(before, source)
    return source and output_kind(project_id, source.node_name, source.params, port), source


def wrong_inputs(node, nodes: dict, project_id: str) -> str | None:
    """Why something connected to ``node`` cannot be used there; None if everything fits."""
    for key, ref in (node.in_ports or {}).items():
        wanted = catalog.input_port(node.node_name, key)
        kind, source = given_kind(ref, nodes, project_id)
        if wanted is None or kind is None or kind in catalog.accepts(wanted["type"]):
            continue
        here, there = (
            catalog.title(n.node_name, (n.gui_meta or {}).get("displayed_name"))
            for n in (node, source)
        )
        return f"'{here}' needs {_NEEDS[wanted['type']]}, but '{there}' gives {_GIVES[kind]}"
    return None
