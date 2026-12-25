"""The names of a table's columns.

Data goes from node to node as plain arrays, without names.  The nodes that read them keep
them in their payload (``columns``, by output), and everything else is traced back to those.
"""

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


def columns_of(ref: str, project_id: str) -> list[str] | None:
    """The names of the columns of ``"node_id:output key"``; None if they are not known."""
    seen = set()
    with get_sync_session() as session:
        while ref and ref not in seen:
            seen.add(ref)
            node_id, _, key = str(ref).partition(":")
            node = session.query(Node).filter_by(id=node_id, project_id=project_id).first()
            if node is None:
                return None
            if found := ((node.payload or {}).get("columns") or {}).get(key):
                return found
            source = resolve_output(node.node_name, key, node.params)
            same = _SAME_AS.get(node.node_name, {}).get(key)
            back = source.key if isinstance(source, Input) else same
            ref = (node.in_ports or {}).get(back) if back else None
    return None
