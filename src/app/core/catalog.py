"""The node catalog: every node's name, parameters and ports, from ``components.json``.

It ships with the code and is read once.  Nothing keeps a copy, so the palette, the
engine and the port table always describe the same nodes.
"""

import functools
import json
from pathlib import Path

# The ports of a subflow, and its place in a workflow that uses it.  That one is not in the file:
# it is a frame around other nodes and never runs, see ``services/subflows/use.py``.
SUBFLOW_INPUT, SUBFLOW_OUTPUT, SUBFLOW_FRAME = "subflow_input", "subflow_output", "subflow"

DATA_LOADER, NETWORK = "data_loader", "sequential_model"

PATH = Path(__file__).with_name("components.json")

# What may be connected to an input of each kind, besides an output of the same kind.
# "node" is anything but data: what a saver takes, and what a loader gives.
_ALSO_ACCEPTS = {
    "model": ("fitted_model",),  # trained again
    "network": ("fitted_model",),  # trained further
    "preprocessor": ("fitted_preprocessor",),
    "node": (
        "model", "fitted_model", "preprocessor", "fitted_preprocessor", "layer", "network",
    ),
}  # fmt: skip


def accepts(kind: str) -> list[str]:
    """The kinds of output an input of this kind takes."""
    if kind == "any":  # what goes into and out of a subflow
        return ["any", "data", "node", *_ALSO_ACCEPTS["node"]]
    also = _ALSO_ACCEPTS.get(kind, ())
    return [kind, *also, "any"] if kind in ("data", "node") else [kind, *also, "node", "any"]


@functools.cache
def raw() -> dict[str, list[dict]]:
    """The file as it is: ``{category: [node, ...]}``."""
    return json.loads(PATH.read_text(encoding="utf-8"))


def _with_accepts(groups: list[dict] | None) -> list[dict] | None:
    return groups and [
        {**g, "ports": [{**p, "accepts": accepts(p["type"])} for p in g["ports"]]} for g in groups
    ]


@functools.cache
def components() -> tuple[dict, ...]:
    """Every node as the API describes it, in palette order."""
    found = []
    for category, items in raw().items():
        for item in items:
            found.append(
                {
                    "id": int(item["component_id"]),
                    "name": item["name"],
                    "displayed_name": item.get("display_name", ""),
                    "description": item.get("description", ""),
                    "order": int(item["component_id"]),
                    "category_name": category.lower().replace(" ", "_"),
                    "type": item.get("type", "general"),
                    "family": item.get("family", "general"),
                    "task": item.get("task", "general"),
                    "params": item.get("parameters"),
                    "inputs": _with_accepts(item.get("inputs")),
                    "outputs": item.get("outputs"),
                }
            )
    return tuple(sorted(found, key=lambda c: c["order"]))


@functools.cache
def _by_name() -> dict[str, dict]:
    return {item["name"]: item for items in raw().values() for item in items}


def component(node_name: str) -> dict | None:
    """A node as the file has it."""
    return _by_name().get(node_name)


@functools.cache
def model_names() -> dict[str, str]:
    """What to call the model that each node makes, for the nodes that make one."""
    models = {n: i["display_name"] for n, i in _by_name().items() if i["type"] == "model"}
    return {**models, NETWORK: "Neural network"}


def dataset_of(params: dict) -> str | None:
    """The name of what a data loader with these params loads: a file goes before a built-in one."""
    path = str(params.get("dataset_path") or "").replace("\\", "/")
    return path.rstrip("/").rsplit("/", 1)[-1] or params.get("dataset_name") or None


def title(node_name: str, displayed_name: str | None = None) -> str:
    """What to call a node in a message: the user's name for it, or else the catalog's."""
    if displayed_name and displayed_name != node_name:
        return displayed_name
    return _by_name().get(node_name, {}).get("display_name") or node_name


def input_port(node_name: str, key: str) -> dict | None:
    """The input with this key, whichever group it is in."""
    groups = _by_name().get(node_name, {}).get("inputs") or []
    return next((p for g in groups for p in g["ports"] if p["key"] == key), None)


def output_port(node_name: str, key: str) -> dict | None:
    """The output with this key.  One in several groups is the same value in each of them."""
    groups = _by_name().get(node_name, {}).get("outputs") or []
    return next((p for g in groups for p in g["ports"] if p["key"] == key), None)


def output_keys(node_name: str) -> list[str]:
    """The keys of all a node's outputs, those of its first group first."""
    groups = _by_name().get(node_name, {}).get("outputs") or []
    return list(dict.fromkeys(p["key"] for g in groups for p in g["ports"]))
