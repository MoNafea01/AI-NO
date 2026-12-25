"""The nodes that only an inference flow has: what is sent, what was trained, and what is answered."""

import math
import os
from typing import Any

import numpy as np

from ..exceptions import DataLoadError, SavedNodeError, ValidationError
from ..images import read_image
from ..repositories import formats, saved
from .custom import _SourceNode

TYPES = ("number", "text")
IMAGE = "image"  # a column that is alone, with a ``shape``: height, width and channels
_MAX_ARRAY_BYTES = 1024**3
TRAINED_KINDS = ("fitted_model", "fitted_preprocessor")


def columns_in(params: dict) -> list[dict]:
    """The columns of a request, ``[{name, type}]``, or what is wrong with them."""
    columns = params.get("columns")
    if not isinstance(columns, list) or not columns:
        raise ValidationError(["Add the columns that a request has first"])
    if any(isinstance(c, dict) and c.get("type") == IMAGE for c in columns):
        return [_image_in(columns)]
    names = set()
    for column in columns:
        name = column.get("name") if isinstance(column, dict) else None
        if not isinstance(name, str) or not name.strip() or column.get("type") not in TYPES:
            raise ValidationError(["Every column needs a name, and is a number or text"])
        if name in names:
            raise ValidationError([f"Two columns are called {name}"])
        names.add(name)
    return columns


def _image_in(columns: list[dict]) -> dict:
    if len(columns) > 1:
        raise ValidationError(["A request has either an image or columns of a table, not both"])
    column, shape = columns[0], columns[0].get("shape")
    if not isinstance(column.get("name"), str) or not column["name"].strip():
        raise ValidationError(["The image needs a name"])
    whole = isinstance(shape, list) and len(shape) == 3 and all(type(n) is int for n in shape)
    if not whole or not all(8 <= n <= 1024 for n in shape[:2]) or shape[2] not in (1, 3):
        raise ValidationError(["The width and height of the image must be from 8 to 1024"])
    return column


def takes_image(columns: list[dict]) -> bool:
    return any(c["type"] == IMAGE for c in columns)


def _as_images(column: dict, rows: list[list]) -> np.ndarray:
    shape = column["shape"]
    if len(rows) * math.prod(shape) * 4 > _MAX_ARRAY_BYTES:
        raise ValidationError(["These are too many images for one request. Send fewer at once"])
    images = np.empty((len(rows), *shape), dtype=np.float32)
    for i, row in enumerate(rows):
        if not isinstance(row, list) or len(row) != 1:
            raise ValidationError([f"Row {i + 1} needs one image"])
        if row[0] is None:
            raise ValidationError([f"Row {i + 1}: {column['name']} is missing"])
        try:
            if not isinstance(row[0], bytes | str):
                raise ValueError("it must be the file in base64")
            images[i] = read_image(row[0], shape)
        except ValueError as e:
            raise ValidationError([f"Row {i + 1}: {column['name']}: {e}"]) from None
    return images


def _value(value: Any, kind: str) -> Any:
    """As the engine has it, or a ``ValueError`` if a column of this kind cannot have it."""
    if value is None:
        return math.nan if kind == "number" else None
    if kind == "text" and isinstance(value, str):
        return value
    if kind == "number" and isinstance(value, int | float) and not isinstance(value, bool):
        number = float(value)  # an OverflowError for a whole number that is too long
        if math.isfinite(number):
            return number
    raise ValueError


def as_table(columns: list[dict], rows: list[list]) -> np.ndarray:
    """Rows of a request as the array that a Data Loader would give; ``null`` is a missing value."""
    if takes_image(columns):
        return _as_images(columns[0], rows)
    if rows and isinstance(rows[0], list) and any(isinstance(v, bytes) for v in rows[0]):
        raise ValidationError(["This takes rows of a table, not an image"])
    table = []
    for number, row in enumerate(rows, start=1):
        if not isinstance(row, list) or len(row) != len(columns):
            raise ValidationError(
                [f"Row {number} needs {len(columns)} values, one for each column"]
            )
        values = []
        for column, value in zip(columns, row, strict=True):
            try:
                values.append(_value(value, column["type"]))
            except (ValueError, OverflowError):
                wanted = "a number" if column["type"] == "number" else "text"
                raise ValidationError(
                    [f"Row {number}: {column['name']} must be {wanted}"]
                ) from None
        table.append(values)
    numbers = all(c["type"] == "number" for c in columns)
    return np.array(table, dtype=float if numbers else object).reshape(len(table), len(columns))


class Request(_SourceNode):
    """The input of an inference flow. While the flow is built it gives its sample row."""

    reported_task = "inference_request"

    def execute(self):
        columns = columns_in(self.params)
        sample = self.params.get("sample")
        if not isinstance(sample, list) or all(v is None for v in sample):
            what = "Choose a sample image" if takes_image(columns) else "Fill in the sample row"
            raise ValidationError([f"{what} first"])
        table = as_table(columns, [sample])
        if takes_image(columns):
            return self._finish("Sample image", table)
        return self._finish("Sample row", table, {"rows": [c["name"] for c in columns]})


class Trained(_SourceNode):
    """A saved result (``saved_id``) that was trained or fitted, and nothing else."""

    reported_task = "inference_trained"

    def execute(self):
        if not self.params.get("saved_id"):
            raise ValidationError(["Choose a trained model or a fitted preprocessor first"])
        row = saved.find(self.project_id, {"saved_id": self.params["saved_id"]})
        if row is None:
            raise SavedNodeError("The saved result was deleted. Choose another one")
        if row.outputs or row.port_type not in TRAINED_KINDS:
            raise ValidationError([f"{row.name} is not a trained model or a fitted preprocessor"])
        file = saved.file_of(row)
        if not file or not os.path.isfile(file):
            raise DataLoadError(f"The file of {row.name} is missing")
        return self._finish(f"Loaded {row.name}", formats.read_file(file)[0])


class Response(_SourceNode):
    """The output of an inference flow."""

    source_ports = ("Value",)
    reported_task = "inference_response"

    def execute(self):
        from ..repositories.execution import EnginePersistence

        data = EnginePersistence.load_output(self._source_ref(), self.project_id)
        return self._finish("Answered", data)
