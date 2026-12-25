"""What a run came to, in a few numbers: shown where there is no room for its results."""

import math

from app.core import catalog

_MOST = 3


def _scores(node) -> tuple[str, float] | None:
    """The name and value that a node adds, if it measures something."""
    preview = (node.payload or {}).get("preview") or [{}]
    if node.node_name == "evaluator":
        found = str((node.params or {}).get("metric", "accuracy")), preview[0].get("value")
    else:
        epochs = (preview[0].get("training") or {}).get("epochs")
        if node.node_name != "nn_fitter" or not epochs:
            return None
        last = epochs[-1]
        name = next((n for n in ("val_accuracy", "accuracy", "val_loss", "loss") if n in last), "")
        found = name, last.get(name)
    is_number = isinstance(found[1], int | float) and math.isfinite(found[1])
    return found if is_number else None


def outcome(nodes: list) -> list[dict]:
    """``{node, name, value}`` of what was measured, or else of how the networks trained."""
    found = [(n, s) for n in nodes if (s := _scores(n))]
    measured = [(n, s) for n, s in found if n.node_name == "evaluator"]
    return [
        {
            "node": catalog.title(n.node_name, (n.gui_meta or {}).get("displayed_name")),
            "name": name,
            "value": value,
        }
        for n, (name, value) in (measured or found)[:_MOST]
    ]
