"""Take a node's type and task from the catalog, by its name.

``nodes.type`` and ``nodes.task`` copied what the registry says for the node's
``node_name`` when it was created, so they could only fall out of step with it.

On SQLite the table is rebuilt, as in ``a3b4c5d6e7f8``: the local edition turns foreign
keys off while it migrates, so that rebuilding does not run the cascades of the rows
that refer to ``nodes``.  A downgrade fills the columns back in from the names below,
which are the registry as it was when this migration was written.

Revision ID: b4c5d6e7f8a9
Revises: a3b4c5d6e7f8
Create Date: 2026-12-22 01:30:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b4c5d6e7f8a9"
down_revision: str | None = "a3b4c5d6e7f8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# node_name: (type, task)
_KINDS = {
    "ridge": ("create_model", "regression"),
    "lasso": ("create_model", "regression"),
    "elastic_net": ("create_model", "regression"),
    "linear_regression": ("create_model", "regression"),
    "sgd_regression": ("create_model", "regression"),
    "svr": ("create_model", "regression"),
    "decision_tree_regressor": ("create_model", "regression"),
    "random_forest_regressor": ("create_model", "regression"),
    "gradient_boosting_regressor": ("create_model", "regression"),
    "adaboost_regressor": ("create_model", "regression"),
    "bagging_regressor": ("create_model", "regression"),
    "knn_regressor": ("create_model", "regression"),
    "gaussian_nb": ("create_model", "classification"),
    "bernoulli_nb": ("create_model", "classification"),
    "multinomial_nb": ("create_model", "classification"),
    "sgd_classifier": ("create_model", "classification"),
    "ridge_classifier": ("create_model", "classification"),
    "logistic_regression": ("create_model", "classification"),
    "svc": ("create_model", "classification"),
    "decision_tree_classifier": ("create_model", "classification"),
    "random_forest_classifier": ("create_model", "classification"),
    "gradient_boosting_classifier": ("create_model", "classification"),
    "adaboost_classifier": ("create_model", "classification"),
    "bagging_classifier": ("create_model", "classification"),
    "knn_classifier": ("create_model", "classification"),
    "standard_scaler": ("create_preprocessor", "scale"),
    "maxabs_scaler": ("create_preprocessor", "scale"),
    "normalizer": ("create_preprocessor", "scale"),
    "minmax_scaler": ("create_preprocessor", "scale"),
    "robust_scaler": ("create_preprocessor", "scale"),
    "label_encoder": ("create_preprocessor", "encode"),
    "onehot_encoder": ("create_preprocessor", "encode"),
    "ordinal_encoder": ("create_preprocessor", "encode"),
    "label_binarizer": ("create_preprocessor", "encode"),
    "knn_imputer": ("create_preprocessor", "impute"),
    "simple_imputer": ("create_preprocessor", "impute"),
    "binarizer": ("create_preprocessor", "binarize"),
    "input_layer": ("create_input", "nn"),
    "dense_layer": ("dense", "nn"),
    "conv2d_layer": ("conv2d", "nn"),
    "maxpool2d_layer": ("maxpool2d", "nn"),
    "flatten_layer": ("flatten", "nn"),
    "dropout_layer": ("dropout", "nn"),
    "batchnorm_layer": ("batchnorm", "nn"),
    "sequential_model": ("sequential", "nn"),
    "model_compiler": ("compile", "compile"),
    "nn_fitter": ("fit_net", "fit_net"),
    "feature_extractor": ("extract_features", "extract_features"),
    "model_fitter": ("fit_model", "fit_model"),
    "predictor": ("predict", "predict"),
    "evaluator": ("evaluate", "evaluate"),
    "preprocessor_fitter": ("fit_preprocessor", "fit_preprocessor"),
    "preprocessor_transformer": ("transform", "transform"),
    "fit_transform_preprocessor": ("fit_transform", "fit_transform"),
    "train_test_splitter": ("train_test_split", "split"),
    "data_loader": ("data_loader", "load_data"),
    "node_loader": ("load_template", "load_node"),
    "node_saver": ("save_node", "save"),
    "splitter": ("splitter", "split"),
    "joiner": ("joiner", "join"),
    "node_template_saver": ("save_template", "save"),
}


def upgrade() -> None:
    if op.get_bind().dialect.name == "sqlite":
        with op.batch_alter_table("nodes", recreate="always") as nodes:
            nodes.drop_column("type")
            nodes.drop_column("task")
    else:
        op.drop_column("nodes", "type")
        op.drop_column("nodes", "task")


def downgrade() -> None:
    with op.batch_alter_table("nodes") as nodes:
        nodes.add_column(sa.Column("task", sa.String(length=255), nullable=True))
        nodes.add_column(sa.Column("type", sa.String(length=255), nullable=True))
    table = sa.table("nodes", sa.column("node_name"), sa.column("type"), sa.column("task"))
    for name, (kind, task) in _KINDS.items():
        op.execute(table.update().where(table.c.node_name == name).values(type=kind, task=task))
    op.execute(table.update().where(table.c.type.is_(None)).values(type="general", task="general"))
