"""The inputs a node cannot run without, named before it runs.

Run without them, these nodes would fail deep inside the engine with a message about
``None``; the runner stops them first and says what to connect.  Only nodes that use
every input are checked: the others take part of their inputs, or give their own,
clearer message (a joiner's two or four parts, a network that must start with an Input).
"""

from app.core import catalog

# Engine classes that need all their inputs.
_CHECKED = {
    "fit_model", "predict", "evaluate", "fit_preprocessor", "transform", "fit_transform",
    "compile", "fit_net", "extract_features",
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
        if port["type"] == "node" and from_file:
            continue
        missing.append(port["name"].replace("_", " "))
    return missing
