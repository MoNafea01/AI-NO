import numpy as np
from sklearn.model_selection import train_test_split

from ..base_node import SAVING_DIR, BaseNode, build_save_path
from ..finite import pair_problem
from ..repositories.execution import EnginePersistence
from ..utils import PayloadBuilder

_SPLIT_DEFAULTS = {"test_size": 0.2, "random_state": 42}
_SPLIT_PARAMS = {"test_size", "train_size", "random_state", "shuffle"}


def is_random(params: dict) -> bool:
    """Whether it splits in another way each time."""
    given = {**_SPLIT_DEFAULTS, **params}
    return given["random_state"] is None and given.get("shuffle") is not False


def split_rows(count: int, params: dict) -> tuple:
    """The numbers of the rows that a node with these params puts in each part."""
    given = {k: v for k, v in params.items() if k in _SPLIT_PARAMS}
    return train_test_split(np.arange(count), **{**_SPLIT_DEFAULTS, **given})


class TrainTestSplit(BaseNode):
    """Splits data into train/test sets.

    Stores port-keyed results: {"0:0": X_train, "0:1": X_test, "0:2": y_train, "0:3": y_test}.
    """

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        given = {k: v for k, v in self.params.items() if k in _SPLIT_PARAMS}
        self.params = {**_SPLIT_DEFAULTS, **given}

    def execute(self):
        in_ports = self.in_ports or {}
        X_ref = in_ports.get("X")
        y_ref = in_ports.get("y")

        self.X = EnginePersistence.load_port(X_ref, self.project_id) if X_ref else None
        self.y = EnginePersistence.load_port(y_ref, self.project_id) if y_ref else None

        err = None
        if self.X is None and self.y is None:
            err = "Failed to load X and y. Please check the provided port refs."
        elif any(isinstance(i, str) for i in [self.X, self.y]):
            err = "Failed to load Nodes (X, y) at least one of them. Please check the provided IDs."

        self.payload = self.split(err)
        return self.payload

    def train_test_split(self, X=None, y=None, **params):
        """Split in a single call so every row of X stays paired with its y."""
        try:
            given = [part for part in (X, y) if part is not None]
            if (
                len(given) == 2
                and (counts := [np.shape(part)[0] for part in given])[0] != counts[1]
            ):
                return pair_problem(*counts), None
            parts = iter(train_test_split(*given, **params))
            none = (None, None)
            return (
                (next(parts), next(parts)) if X is not None else none,
                (next(parts), next(parts)) if y is not None else none,
            )
        except Exception as e:
            return f"Error splitting data: {e}", None

    def split(self, err=None):
        if err:
            return err
        try:
            out1, out2 = self.train_test_split(X=self.X, y=self.y, **self.params)
            if isinstance(out1, str) or isinstance(out2, str):
                return out1

            X_train, X_test = out1
            y_train, y_test = out2

            port_data = {
                "0:0": X_train,
                "0:1": X_test,
                "0:2": y_train,
                "0:3": y_test,
            }

            payload = PayloadBuilder.build_payload(
                "Data",
                port_data,
                "train_test_split",
                node_type="splitter",
                task="split",
                node_id=self.node_id,
                project_id=self.project_id,
                params=self.params,
                location_x=self.location_x,
                location_y=self.location_y,
                in_ports=self.in_ports,
                displayed_name=self.displayed_name,
            )

            EnginePersistence.save_result(
                payload, path=build_save_path(SAVING_DIR, self.project_id, self.workflow_id)
            )
            payload.pop("node_data", None)
            return payload
        except Exception as e:
            return f"Error splitting data (train test split): {e}"
