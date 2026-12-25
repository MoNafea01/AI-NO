import os

import pandas as pd

from app.core.storage import resolve_dataset_path

from .. import seen
from ..base_node import SAVING_DIR, BaseNode, build_save_path
from ..cancellation import cancel_check
from ..configs.defaults import DATASETS as datasets
from ..images import is_image_set, load_images
from ..progress import progress_report
from ..repositories import formats
from ..repositories.execution import EnginePersistence
from ..utils import NodeNameHandler, PayloadBuilder


def _describe(count: int, classes: list[str]) -> str:
    """What images there are, and which class each number is."""
    return f"{count} images: " + ", ".join(f"{i} = {name}" for i, name in enumerate(classes))


class BaseDataLoader:
    """Abstract base class for all data loaders."""

    columns: tuple[list[str] | None, list[str] | None] = (None, None)  # of X and of y
    classes: list[str] | None = None  # what the numbers in y stand for
    note = ""
    marks = None  # the fingerprint of each image

    def load(self):
        raise NotImplementedError("Subclasses must implement the load method.")


class PredefinedDataLoader(BaseDataLoader):
    """Loads predefined datasets like iris or diabetes."""

    def __init__(self, dataset_name, project_id, random_state=42):
        self.dataset_name = dataset_name
        self.project_id = project_id
        self.random_state = random_state

    def load(self):
        try:
            if self.dataset_name not in datasets.keys():
                return f"Unsupported dataset name: {self.dataset_name}", None
            load = datasets[self.dataset_name]
            # A generated dataset is the same on every run, unless its seed is left empty.
            generated = self.dataset_name.startswith("make_")
            if generated:
                return load(random_state=self.random_state)
            found = load()
            if "target_names" in found:
                self.classes = [str(n) for n in found.target_names]
            if "feature_names" in found:
                self.columns = ([str(n) for n in found.feature_names], ["target"])
            else:
                self.note = _describe(len(found.data), found.target_names)
            return found.data, found.target
        except Exception as e:
            return f"Error loading data: {e}", None


class CustomDataLoader(BaseDataLoader):
    def __init__(
        self, dataset_path, project_id, image_size=128, images_per_class=0, random_state=42
    ):
        self.dataset_path = dataset_path
        self.project_id = project_id
        self.image_size = image_size
        self.images_per_class = images_per_class
        self.random_state = random_state

    def load(self):
        try:
            path = resolve_dataset_path(str(self.dataset_path), self.project_id)
            extension = os.path.splitext(path)[1].lower()

            if formats.is_outputs(path):  # downloaded from a data loader
                found = formats.read_dataset(path)
                X, y = (found.get(key, {}).get("value") for key in ("X", "y"))
                if getattr(X, "ndim", 2) == 1:  # a table of one column
                    X = X.reshape(-1, 1)
                self.columns = tuple(found.get(key, {}).get("columns") for key in ("X", "y"))

            elif is_image_set(path):
                stop_if_cancelled, report = cancel_check(), progress_report()

                def on_part(done: int, total: int) -> None:
                    stop_if_cancelled()
                    report(done=done, total=total, unit="images")

                found = load_images(
                    path,
                    self.image_size,
                    self.images_per_class,
                    on_part,
                    seed=self.random_state,
                )
                X, y = found.images, found.labels
                self.classes, self.marks = found.classes, found.marks
                self.note = _describe(len(X), found.classes)
                if found.unreadable:
                    self.note += f" ({found.unreadable} could not be read)"

            elif extension in (".csv", ".tsv", ".xlsx"):
                if extension == ".xlsx":
                    data = pd.read_excel(path)
                else:
                    data = pd.read_csv(path, sep="\t" if extension == ".tsv" else ",")
                # The last column is the target, unless it is the only one.
                names = [str(name) for name in data.columns]
                if data.shape[1] == 1:
                    X, y = data.values, None
                    self.columns = (names, None)
                else:
                    X, y = data.iloc[:, :-1].values, data.iloc[:, -1].values
                    self.columns = (names[:-1], names[-1:])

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
    def create(dataset_name=None, dataset_path=None, project_id=None, random_state=42, **images):
        if dataset_path:
            return CustomDataLoader(dataset_path, project_id, random_state=random_state, **images)
        elif dataset_name:
            return PredefinedDataLoader(dataset_name, project_id, random_state)
        else:
            return UnSupportedDataLoader(dataset_name)


class DataLoader(BaseNode):
    """Facade for loading data using different strategies.

    Stores port-keyed results: {"0:0": X, "0:1": y} for "X and y" output group.
    """

    def __init__(
        self,
        dataset_name=None,
        dataset_path=None,
        image_size=128,
        images_per_class=0,
        random_state=42,
        **kwargs,
    ):
        self.dataset_name = dataset_name
        self.dataset_path = dataset_path
        self.random_state = random_state
        self.images = {"image_size": image_size, "images_per_class": images_per_class}
        super().__init__(**kwargs)

    def execute(self):
        self.loader = DataLoaderFactory.create(
            self.dataset_name,
            self.dataset_path,
            self.project_id,
            random_state=self.random_state,
            **self.images,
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
                self.loader.note or f"data loaded: {dataset_name}",
                port_data,
                "data_loader",
                node_type="loader",
                task="load_data",
                node_id=self.node_id,
                project_id=self.project_id,
                location_x=self.location_x,
                location_y=self.location_y,
                in_ports=self.in_ports,
                params={"dataset_name": dataset_name, "dataset_path": dataset_path},
                displayed_name=self.displayed_name,
                columns=dict(zip(("X", "y"), self.loader.columns)),
                classes={"y": self.loader.classes} if self.loader.classes else None,
            )

            kept = EnginePersistence.save_result(
                payload, path=build_save_path(SAVING_DIR, self.project_id, self.workflow_id)
            )
            seen.keep_beside(kept["node_data"], self.loader.marks)
            payload.pop("node_data", None)
            return payload
        except Exception as e:
            return f"Error building payload: {e}"
