from collections import Counter

import numpy as np
from sklearn.metrics import log_loss

from ..base_node import SAVING_DIR, BaseNode, build_save_path
from ..columns import class_names_of
from ..configs.defaults import METRICS as metrics
from ..finite import data_problem
from ..repositories.execution import EnginePersistence
from ..utils import PayloadBuilder, model_input, why_not

_CLASS_METRICS = {"accuracy", "f1", "precision", "recall"}
_MOST_CLASSES = 50  # that are kept, the worst first
_MOST_INSTEAD = 20  # of what one class is mistaken for


def _targets(y_true):
    """The classes, from one-hot targets or a single column too."""
    y_true = np.asarray(y_true)
    if y_true.ndim == 2:
        return y_true.argmax(axis=1) if y_true.shape[1] > 1 else y_true.ravel()
    return y_true


def _classes(y_pred):
    """The classes that were predicted, from probabilities too."""
    y_pred = np.asarray(y_pred)
    if y_pred.ndim == 2 and y_pred.shape[1] > 1:
        return y_pred.argmax(axis=1)
    if y_pred.ndim == 2:
        y_pred = y_pred.ravel()
        if y_pred.dtype.kind == "f":
            y_pred = (y_pred > 0.5).astype(int)
    return y_pred


def by_class(y_true, y_pred, names: list[str] | None = None) -> dict:
    """How many of each class are right, and what the others were taken for.

    ``{"classes": how many there are, "groups": [{answer, total, right, instead: [[said, count]]}]}``
    """

    def name(value) -> str:
        if isinstance(value, float) and value.is_integer():
            value = int(value)
        if names and isinstance(value, int) and 0 <= value < len(names):
            return names[value]
        return str(value)

    pairs = Counter(zip(_targets(y_true).tolist(), _classes(y_pred).tolist(), strict=True))
    groups: dict = {}
    for (wanted, said), count in pairs.most_common():
        group = groups.setdefault(
            wanted, {"answer": name(wanted), "total": 0, "right": 0, "instead": []}
        )
        group["total"] += count
        if said == wanted:
            group["right"] = count
        elif len(group["instead"]) < _MOST_INSTEAD:
            group["instead"].append([name(said), count])
    worst = sorted(groups.values(), key=lambda g: (g["right"] / g["total"], g["answer"]))
    return {"classes": len(worst), "groups": worst[:_MOST_CLASSES]}


def compute_metric(metric, y_true, y_pred, labels=None):
    """Apply a metric to predictions in whatever form the model produces them.

    Networks return probabilities where scikit-learn models return classes, so
    class metrics first reduce those to classes; log loss needs them as they are.
    """
    y_true, y_pred = np.asarray(y_true), np.asarray(y_pred)
    columns = y_pred.shape[1] if y_pred.ndim == 2 else None

    if metric == "log_loss" or metric in _CLASS_METRICS:
        y_true = _targets(y_true)

    if metric == "log_loss":
        if columns is None:
            raise ValueError("log_loss needs a model that predicts probabilities")
        if columns == 1:
            y_pred = np.hstack([1 - y_pred, y_pred])
        # Naming the classes lets a split that misses one of them be scored.
        return log_loss(
            y_true, y_pred, labels=np.arange(y_pred.shape[1]) if labels is None else labels
        )

    if metric in _CLASS_METRICS:
        y_pred = _classes(y_pred)
        if metric == "accuracy":
            return metrics[metric](y_true, y_pred)
        # "binary" scores class 1, which only means something for 0/1 labels.
        found = set(np.unique(y_true).tolist()) | set(np.unique(y_pred).tolist())
        average = "binary" if found <= {0, 1} else "weighted"
        return metrics[metric](y_true, y_pred, average=average)

    return metrics[metric](y_true, y_pred.ravel())


class Evaluator(BaseNode):
    def __init__(self, **kwargs):
        self.metric = kwargs.pop("metric", "accuracy")
        super().__init__(**kwargs)

    def execute(self):
        in_ports = self.in_ports or {}
        model_ref = in_ports.get("Model")
        X_ref = in_ports.get("X")
        y_ref = in_ports.get("y")

        self.y = EnginePersistence.load_port(y_ref, self.project_id) if y_ref else None
        if isinstance(self.y, str):
            self.payload = f"Failed to load y. {self.y}"
            return self.payload

        # Load model from port
        if model_ref:
            model = EnginePersistence.load_port(model_ref, self.project_id)
        else:
            model = None

        # Load X from port
        self.X = EnginePersistence.load_port(X_ref, self.project_id) if X_ref else None

        err = None
        if model is None or self.X is None or self.y is None:
            err = "Evaluation needs Model, X and y. Please check that all three are connected."
        elif any(isinstance(i, str) for i in [model, self.X, self.y]):
            err = "Failed to load Nodes. At least one port ref returned an error."
        else:
            err = data_problem(model, self.X, self.y)

        if err:
            self.payload = err
            return self.payload

        try:
            labels = None
            self.X = model_input(model, self.X)
            if self.metric == "log_loss" and hasattr(model, "predict_proba"):
                y_pred, labels = model.predict_proba(self.X), model.classes_
            else:
                y_pred = model.predict(self.X)
        except Exception as e:
            self.payload = why_not("predicting data", model, e)
            return self.payload

        self.payload = self.evaluate(self.y, y_pred, labels=labels)
        return self.payload

    def evaluate(self, y_true, y_pred, err=None, labels=None):
        if err:
            return err
        try:
            if self.metric not in metrics.keys():
                return f"Unsupported metric: {self.metric}"

            output = round(float(compute_metric(self.metric, y_true, y_pred, labels)), 3)

            payload = PayloadBuilder.build_payload(
                f"{self.metric} score",
                output,
                "evaluator",
                node_type="metric",
                task="evaluate",
                node_id=self.node_id,
                in_ports=self.in_ports,
                project_id=self.project_id,
                displayed_name=self.displayed_name,
                params={"metric": self.metric},
                location_x=self.location_x,
                location_y=self.location_y,
            )
            if self.metric in _CLASS_METRICS:
                names = class_names_of((self.in_ports or {}).get("y"), self.project_id)
                payload["by_class"] = by_class(y_true, y_pred, names)

            EnginePersistence.save_result(
                payload, build_save_path(SAVING_DIR, self.project_id, self.workflow_id)
            )
            payload.pop("node_data", None)
            return payload
        except Exception as e:
            return f"Error creating evaluation payload: {e}"
