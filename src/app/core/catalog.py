"""The node catalog: every node's name, parameters and ports, from ``components.json``.

It ships with the code and is read once.  Nothing keeps a copy, so the palette, the
engine and the port table always describe the same nodes.
"""

import functools
import json
from pathlib import Path

# The ports of a subflow, and its place in a workflow that uses it.  That one is not in the file:
# it is a frame around other nodes and never runs, see ``services/subflow_use.py``.
SUBFLOW_INPUT, SUBFLOW_OUTPUT, SUBFLOW_FRAME = "subflow_input", "subflow_output", "subflow"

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


def title(node_name: str, displayed_name: str | None = None) -> str:
    """What to call a node in a message: the user's name for it, or else the catalog's."""
    if displayed_name and displayed_name != node_name:
        return displayed_name
    return _by_name().get(node_name, {}).get("display_name") or node_name


def input_port(node_name: str, key: str) -> dict | None:
    """The input with this key, whichever group it is in."""
    groups = _by_name().get(node_name, {}).get("inputs") or []
    return next((p for g in groups for p in g["ports"] if p["key"] == key), None)


def output_port(node_name: str, port: str) -> dict | None:
    """The output at ``"group:port"``."""
    groups = _by_name().get(node_name, {}).get("outputs") or []
    try:
        group, position = (int(n) for n in (port or "0:0").split(":"))
        return groups[group]["ports"][position]
    except (ValueError, IndexError):
        return None


@functools.cache
def _outputs() -> dict[str, tuple[str, dict[str, str]]]:
    return {
        item["name"]: (
            item["type"],
            {
                f"{g}:{p}": port["key"]
                for g, group in enumerate(item["outputs"] or [])
                for p, port in enumerate(group["ports"])
            },
        )
        for items in raw().values()
        for item in items
    }


def output_keys(node_name: str) -> tuple[str, dict[str, str]]:
    """A node's type, and the key of the output at each ``"group:port"``."""
    return _outputs().get(node_name, ("", {}))
