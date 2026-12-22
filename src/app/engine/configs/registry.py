"""node_name → how the engine runs it, read from ``components.json``.

The catalog file is the one description of every node; this module only gives the
engine its view of it:

- ``node_type``: the key of the engine class in ``NODE_CLASS_REGISTRY``, its ``type`` in the file
- ``category``: the node's ``family`` (``linear_models``, ``scaler``, …)
- ``task``: what it does (``regression``, ``scale``, ``fit_model``, …)
- ``defaults``: each listed parameter's ``default``, given to a new node
- ``metadata``: what a model or preprocessor keeps in its params to name itself, set on
  every new node over what the user sent
"""

from app.core import catalog


def _metadata(item: dict) -> dict:
    if item["type"] == "create_model":
        return {"model_name": item["name"], "model_type": item["family"], "task": item["task"]}
    if item["type"] == "create_preprocessor":
        return {
            "preprocessor_name": item["name"],
            "preprocessor_type": item["family"],
            "task": "preprocessing",
        }
    return {}


def _entry(item: dict) -> dict:
    return {
        "node_type": item["type"],
        "category": item["family"],
        "task": item["task"],
        "defaults": {p["name"]: p["default"] for p in item.get("parameters") or []},
        "metadata": _metadata(item),
    }


NODE_REGISTRY = {item["name"]: _entry(item) for items in catalog.raw().values() for item in items}


def resolve_node(node_name: str) -> dict | None:
    """Look up node metadata from registry. Returns None if unknown."""
    return NODE_REGISTRY.get(node_name)


VALID_NODE_NAMES = frozenset(NODE_REGISTRY.keys())
