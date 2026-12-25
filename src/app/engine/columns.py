"""The names of a table's columns, and of the classes in a target.

Data goes from node to node as plain arrays, without names.  The nodes that read them keep
them in their payload (``columns``, by output), and everything else is traced back to those.
"""

import re

from app.db.sql.models.node import Node
from app.engine.configs.ports import Input, resolve_output
from app.engine.repositories.db import get_sync_session

# Outputs with the same columns as one of the node's inputs.  A preprocessor may add or remove
# some, so whoever uses the names must check their number (``formats.column_names``).
_SAME_AS = {
    "train_test_splitter": {"x_train": "X", "x_test": "X", "y_train": "y", "y_test": "y"},
    "fit_transform_preprocessor": {"transformed_data": "Data"},
    "preprocessor_transformer": {"transformed_data": "Data"},
    "subflow_input": {"Value": "Value"},
    "subflow_output": {"Value": "Value"},
    "inference_response": {"Value": "Value"},
}


# These change the numbers of the classes.
_CHANGES_CLASSES = ("fit_transform_preprocessor", "preprocessor_transformer")


def columns_of(ref: str, project_id: str) -> list[str] | None:
    """The names of the columns of ``"node_id:output key"``; None if they are not known."""
    return _follow(ref, project_id, lambda node, key: _kept(node, "columns", key))


def class_names_of(ref: str, project_id: str) -> list[str] | None:
    """What the numbers 0, 1, … of this target stand for; None if it is not known."""

    def names(node, key):
        if node.node_name in _CHANGES_CLASSES:
            return []
        return _kept(node, "classes", key) or (_in_message(node) if key == "y" else None)

    return _follow(ref, project_id, names) or None


def _kept(node: Node, what: str, key: str) -> list[str] | None:
    return ((node.payload or {}).get(what) or {}).get(key)


def _in_message(node: Node) -> list[str] | None:
    """From "120 images: 0 = glass, 1 = paper", as data loaded before 0.7.1 has them only there."""
    message = str((node.payload or {}).get("message") or "")
    if node.node_name != "data_loader" or not re.match(r"\d+ images: 0 = ", message):
        return None
    text = re.sub(r" \(\d+ could not be read\)$", "", message.partition(": ")[2])
    return re.split(r", \d+ = ", text.removeprefix("0 = "))


def _follow(ref: str, project_id: str, find) -> list[str] | None:
    """What ``find(node, output key)`` gives for the first node on the way back that knows (not None)."""
    seen = set()
    with get_sync_session() as session:
        while ref and ref not in seen:
            seen.add(ref)
            node_id, _, key = str(ref).partition(":")
            node = session.query(Node).filter_by(id=node_id, project_id=project_id).first()
            if node is None:
                return None
            if (found := find(node, key)) is not None:
                return found
            source = resolve_output(node.node_name, key, node.params)
            same = _SAME_AS.get(node.node_name, {}).get(key)
            back = source.key if isinstance(source, Input) else same
            ref = (node.in_ports or {}).get(back) if back else None
    return None
