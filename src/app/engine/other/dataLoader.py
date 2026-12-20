import os

import pandas as pd

from app.core.storage import resolve_dataset_path

from ..base_node import SAVING_DIR, BaseNode, build_save_path
from ..configs.defaults import DATASETS as datasets
from ..repositories.execution import EnginePersistence
from ..utils import NodeNameHandler, PayloadBuilder, load_data


class BaseDataLoader:
    """Abstract base class for all data loaders."""

    def load(self):
        raise NotImplementedError("Subclasses must implement the load method.")


class PredefinedDataLoader(BaseDataLoader):
    """Loads predefined datasets like iris or diabetes."""

    def __init__(self, dataset_name, project_id):
        self.dataset_name = dataset_name
        self.project_id = project_id

    def load(self):
        try:
            if self.dataset_name not in datasets.keys():
                return f"Unsupported dataset name: {self.dataset_name}", None
            load = datasets[self.dataset_name]
            # The generated datasets are seeded so that a re-run gives the same data.
            generated = self.dataset_name.startswith("make_")
            X, y = load(random_state=42) if generated else load(return_X_y=True)
            return X, y
        except Exception as e:
            return f"Error loading data: {e}", None


class CustomDataLoader:
    def __init__(self, dataset_path, project_id):
        self.dataset_path = dataset_path
        self.project_id = project_id

    def load(self):
        try:
            path = resolve_dataset_path(str(self.dataset_path), self.project_id)
            extension = os.path.splitext(path)[1].lower()

            if os.path.isdir(path):
                X, y, _ = load_data(path)

            elif extension == ".pkl":
                data = EnginePersistence.load_data(path, project_id=self.project_id)
                if isinstance(data, str):
                    return "a .pkl dataset must come from this project's own artifacts", None
                X, y = data

            elif extension in (".csv", ".tsv", ".xlsx"):
                if extension == ".xlsx":
                    data = pd.read_excel(path)
                else:
                    data = pd.read_csv(path, sep="\t" if extension == ".tsv" else ",")
                # The last column is the target, unless it is the only one.
                if data.shape[1] == 1:
                    X, y = data.values, None
                else:
                    X, y = data.iloc[:, :-1].values, data.iloc[:, -1].values

            else:
                return f"Unsupported file format: {extension}", None

            return X, y
        except Exception as e:
            return f"Error loading data: {e}", None


class UnSupportedDataLoader(BaseDataLoader):
    """Data loader for unsupported datasets."""

    def __init__(self, dataset_name):
        self.dataset_name = dataset_name

    def load(self):
        return "Choose a built-in dataset or one of your files first", None


class DataLoaderFactory:
    """Factory class for creating data loaders."""

    @staticmethod
    def create(dataset_name=None, dataset_path=None, project_id=None):
        if dataset_path:
            return CustomDataLoader(dataset_path, project_id)
        elif dataset_name:
            return PredefinedDataLoader(dataset_name, project_id)
        else:
            return UnSupportedDataLoader(dataset_name)


class DataLoader(BaseNode):
    """Facade for loading data using different strategies.

    Stores port-keyed results: {"0:0": X, "0:1": y} for "X and y" output group.
    """

    def __init__(self, dataset_name=None, dataset_path=None, **kwargs):
        self.dataset_name = dataset_name
        self.dataset_path = dataset_path
        super().__init__(**kwargs)

    def execute(self):
        self.loader = DataLoaderFactory.create(
            self.dataset_name, self.dataset_path, self.project_id
        )

        X, y = self.loader.load()
        if isinstance(X, str):
            self.payload = X
            return self.payload

        self.payload = self._build_payload(self.dataset_name, self.dataset_path, X, y)
        return self.payload

    def _build_payload(self, dataset_name, dataset_path, X, y):
        try:
            if dataset_path:
                dataset_name, _ = NodeNameHandler.handle_name(dataset_path)

            port_data = {"0:0": X, "0:1": y}

            payload = PayloadBuilder.build_payload(
                f"data loaded: {dataset_name}",
                port_data,
                "data_loader",
                node_type="loader",
                task="load_data",
                node_id=self.node_id,
                project_id=self.project_id,
                component_id=self.component_id,
                location_x=self.location_x,
                location_y=self.location_y,
                in_ports=self.in_ports,
                out_ports=self.out_ports,
                params={"dataset_name": dataset_name, "dataset_path": dataset_path},
                displayed_name=self.displayed_name,
            )

            EnginePersistence.save_result(
                payload, path=build_save_path(SAVING_DIR, self.project_id, self.workflow_id)
            )
            payload.pop("node_data", None)
            return payload
        except Exception as e:
            return f"Error building payload: {e}"
