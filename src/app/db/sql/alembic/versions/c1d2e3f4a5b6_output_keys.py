"""Connections name an output by its key, not by its position

``"<node>:0:2"`` becomes ``"<node>:y_train"``, and the second copy of each connection, in the
``out_ports`` of the node it comes from, goes.  Results that are still valid stay so: what a node
was computed from is rewritten in the same way, with the hashes that follow from it.

Revision ID: c1d2e3f4a5b6
Revises: b9c0d1e2f3a4
Create Date: 2026-12-22 23:50:00.000000

"""

import hashlib
import json
import uuid
from collections.abc import Callable, Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "c1d2e3f4a5b6"
down_revision: str | None = "b9c0d1e2f3a4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# To read and write ids as they are stored.
_KEY = sa.Uuid(as_uuid=False).with_variant(sa.String(32), "sqlite")
_JSON = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")

# The outputs of each node when this was written, group by group.
_GROUPS = {
    "data_loader": "X y | X | y",
    "node_loader": "node | data",
    "model_fitter": "fitted_model | fitted_model X y",
    "nn_fitter": "fitted_model | fitted_model X y",
    "predictor": "predictions | fitted_model X predictions",
    "preprocessor_fitter": "fitted_preprocessor | fitted_preprocessor data",
    "preprocessor_transformer": "transformed_data | fitted_preprocessor transformed_data",
    "fit_transform_preprocessor": "fitted_preprocessor transformed_data",
    "evaluator": "evaluation_results | model evaluation_results",
    "train_test_splitter": "x_train x_test y_train y_test | train_data test_data"
    " | x_train x_test | y_train y_test",
    "splitter": "data_1 data_2 | data_1 data_2 data_3 data_4 | data_1 | data_2 | data_3 | data_4",
    "model_compiler": "compiled_model",
    "feature_extractor": "features",
    "joiner": "data",
    "subflow_input": "Value",
    "subflow_output": "Value",
}
_ONLY = {
    "model": "linear_regression ridge lasso elastic_net sgd_regression logistic_regression"
    " ridge_classifier sgd_classifier svr svc decision_tree_regressor decision_tree_classifier"
    " random_forest_regressor random_forest_classifier gradient_boosting_regressor"
    " gradient_boosting_classifier adaboost_regressor adaboost_classifier bagging_regressor"
    " bagging_classifier gaussian_nb multinomial_nb bernoulli_nb knn_classifier knn_regressor"
    " sequential_model",
    "preprocessor": "standard_scaler maxabs_scaler robust_scaler minmax_scaler normalizer"
    " label_encoder onehot_encoder ordinal_encoder label_binarizer simple_imputer knn_imputer"
    " binarizer",
    "layer": "input_layer conv2d_layer dense_layer maxpool2d_layer dropout_layer flatten_layer"
    " batchnorm_layer",
}
_GROUPS |= {name: key for key, names in _ONLY.items() for name in names.split()}
_KEYS = {
    name: {
        f"{g}:{p}": key
        for g, group in enumerate(groups.split(" | "))
        for p, key in enumerate(group.split())
    }
    for name, groups in _GROUPS.items()
}
_PLACES = {
    name: {key: place for place, key in reversed(places.items())} for name, places in _KEYS.items()
}

Ports = dict[str, str] | None


def _id(value: object) -> str:
    try:
        return str(uuid.UUID(str(value)))
    except ValueError:
        return str(value)


def _by_key(names: dict[str, str], ref: str) -> str:
    node_id, _, place = ref.partition(":")
    key = _KEYS.get(names.get(_id(node_id), ""), {}).get(place or "0:0")
    return f"{node_id}:{key}" if key else ref


def _by_place(names: dict[str, str], ref: str) -> str:
    node_id, _, key = ref.partition(":")
    place = _PLACES.get(names.get(_id(node_id), ""), {}).get(key)
    return f"{node_id}:{place}" if place else ref


def _hash(node_name: str, node_id: str, inputs: dict) -> str:
    """``dag.compute_node_hash`` as it was when this was written."""
    parents = [_id(str(ref).partition(":")[0]) for ref in (inputs.get("in_ports") or {}).values()]
    hashes = inputs.get("parents") or {}
    content = {
        "engine": inputs.get("engine"),
        "node_name": node_name,
        "params": inputs.get("params") or {},
        **({"out_ports": inputs["out_ports"]} if "out_ports" in inputs else {}),
        "in_ports": inputs.get("in_ports") or {},
        "parent_hashes": sorted(hashes[p] for p in parents if p in hashes),
        "node_id": node_id,
        "fingerprint": inputs.get("fingerprint") or "",
    }
    text = json.dumps(content, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _without_copy(found: dict) -> dict:
    return {k: v for k, v in found.items() if k != "out_ports"}


def _convert(change: Callable[[dict, str], str]) -> None:
    """Rewrite every connection."""
    db = op.get_bind()

    def ins(names: dict[str, str], ports: Ports) -> Ports:
        return ports and {k: change(names, v) if v else v for k, v in ports.items()}

    def entries(found: list[dict]) -> list[dict]:
        names = {_id(e["id"]): e["node_name"] for e in found}
        return [
            {
                **_without_copy(e),
                **({"in_ports": ins(names, e["in_ports"])} if "in_ports" in e else {}),
            }
            for e in found
        ]

    for name, column in (("workflow_snapshots", "snapshot"), ("subflow_versions", "nodes")):
        table = sa.table(name, sa.column("id", _KEY), sa.column(column, _JSON))
        for key, found in db.execute(sa.select(table)).all():
            changed = entries(found or [])
            if changed != (found or []):
                db.execute(table.update().where(table.c.id == key).values({column: changed}))

    nodes = sa.table(
        "nodes",
        sa.column("id", _KEY),
        sa.column("node_name", sa.String),
        *(sa.column(n, sa.JSON) for n in ("in_ports", "payload")),
    )
    rows = {_id(r.id): r for r in db.execute(sa.select(nodes)).all()}
    names = {node_id: r.node_name for node_id, r in rows.items()}

    # What each result was computed from, by its hash.
    made = {}
    for node_id, row in rows.items():
        inputs = (row.payload or {}).get("exec_inputs")
        if inputs:
            made[_hash(row.node_name, node_id, inputs)] = node_id
    hashes: dict[str, str] = {}
    results: dict[str, dict] = {}

    def renewed(old: str) -> str:
        """The hash that takes the place of ``old``, after those of the nodes before it."""
        if old in hashes or old not in made:
            return hashes.get(old, old)
        node_id = made[old]
        inputs = rows[node_id].payload["exec_inputs"]
        results[node_id] = {
            **_without_copy(inputs),
            "in_ports": ins(names, inputs.get("in_ports")),
            "parents": {k: renewed(v) for k, v in (inputs.get("parents") or {}).items()},
        }
        hashes[old] = _hash(rows[node_id].node_name, node_id, results[node_id])
        return hashes[old]

    for old in made:
        renewed(old)

    for node_id, row in rows.items():
        values = {"in_ports": ins(names, row.in_ports)}
        if node_id in results:
            values["payload"] = {**row.payload, "exec_inputs": results[node_id]}
            if row.payload.get("exec_hash"):
                values["payload"]["exec_hash"] = renewed(row.payload["exec_hash"])
        if any(v != getattr(row, k) for k, v in values.items()):
            db.execute(nodes.update().where(nodes.c.id == row.id).values(values))

    cache = sa.table("execution_cache", sa.column("id", sa.Integer), sa.column("hash", sa.String))
    for key, old in db.execute(sa.select(cache)).all():
        if hashes.get(old, old) != old:
            db.execute(cache.update().where(cache.c.id == key).values(hash=hashes[old]))


def upgrade() -> None:
    _convert(_by_key)
    op.drop_column("nodes", "out_ports")


def downgrade() -> None:
    """Everything runs again after this, as the results were made without ``out_ports``."""
    op.add_column("nodes", sa.Column("out_ports", sa.JSON(), nullable=True))
    _convert(_by_place)
