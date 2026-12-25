"""The nodes that only an inference flow has: what is sent, what was trained, and what is answered."""

import math
import os
from typing import Any

import numpy as np

from ..exceptions import DataLoadError, SavedNodeError, ValidationError
from ..repositories import formats, saved
from .custom import _SourceNode

TYPES = ("number", "text")
TRAINED_KINDS = ("fitted_model", "fitted_preprocessor")


def columns_in(params: dict) -> list[dict]:
    """The columns of a request, ``[{name, type}]``, or what is wrong with them."""
    columns = params.get("columns")
    if not isinstance(columns, list) or not columns:
        raise ValidationError(["Add the columns that a request has first"])
    names = set()
    for column in columns:
        name = column.get("name") if isinstance(column, dict) else None
        if not isinstance(name, str) or not name.strip() or column.get("type") not in TYPES:
            raise ValidationError(["Every column needs a name, and is a number or text"])
        if name in names:
            raise ValidationError([f"Two columns are called {name}"])
        names.add(name)
    return columns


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
            raise ValidationError(["Fill in the sample row first"])
        table = as_table(columns, [sample])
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
