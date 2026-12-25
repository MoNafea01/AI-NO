"""Refuses data that a model cannot be given, and says what to do: NaN, infinite values, X without its y."""

import math
from typing import Any

import numpy as np
import pandas as pd
from sklearn.utils import get_tags


def count_bad(data: Any) -> tuple[int, int]:
    """How many missing (NaN, None) and how many infinite values ``data`` holds."""
    if isinstance(data, float | np.floating):
        return int(math.isnan(data)), int(math.isinf(data))
    if hasattr(data, "columns"):  # DataFrame
        return _total(data.iloc[:, i].to_numpy() for i in range(data.shape[1]))
    if isinstance(data, pd.Series):
        data = data.to_numpy()
    if hasattr(data, "tocoo"):  # sparse: only the stored values can be bad
        data = data.tocoo().data
    if isinstance(data, np.ndarray):
        return _count_array(data)
    if isinstance(data, list | tuple):
        return _total(data)
    return 0, 0


def _count_array(values: np.ndarray) -> tuple[int, int]:
    if values.dtype.kind in "fc":
        if np.isfinite(values).all():
            return 0, 0
        return int(np.isnan(values).sum()), int(np.isinf(values).sum())
    if values.dtype.kind == "O":  # a table with text in it
        infinite = sum(isinstance(v, float | np.floating) and math.isinf(v) for v in values.ravel())
        return int(pd.isna(values).sum()), infinite
    return 0, 0


def _total(parts) -> tuple[int, int]:
    counts = [count_bad(part) for part in parts]
    return sum(c[0] for c in counts), sum(c[1] for c in counts)


def _some(count: int, what: str) -> str:
    return f"{count} {what} value{'' if count == 1 else 's'}"


def _takes_missing(model) -> bool:
    """Whether a scikit-learn model handles NaN in X itself, as trees and forests do."""
    # A network has no tags; nothing at all has none either.
    return hasattr(model, "__sklearn_tags__") and get_tags(model).input_tags.allow_nan


def pair_problem(examples: int, answers: int) -> str:
    return (
        f"X has {examples} {'example' if examples == 1 else 'examples'}, but y has {answers} "
        f"{'answer' if answers == 1 else 'answers'}. Each example needs its own answer. Check that "
        "both come from the same part of the data, such as x_train with y_train"
    )


def _unpaired(x, y) -> str | None:
    if x is None or y is None:
        return None
    given, answers = np.shape(x), np.shape(y)
    # What one value or one row stands for depends on the model.
    if len(given) < 2 or not answers or given[0] in (answers[0], math.prod(answers)):
        return None
    return pair_problem(given[0], answers[0])


def data_problem(model, X=None, y=None) -> str | None:  # noqa: N803
    """Why ``model`` must not be given this data, and what to do about it; None if it is fine."""
    if problem := _unpaired(X, y):
        return problem
    for name, data in (("X", X), ("y", y)):
        missing, infinite = count_bad(data)
        if name == "X" and missing and _takes_missing(model):
            missing = 0
        if not missing and not infinite:
            continue
        found = [_some(missing, "missing") + " (NaN)"] if missing else []
        found += [_some(infinite, "infinite")] if infinite else []
        if name == "y":
            advice = "Remove those rows from the dataset first"
        elif infinite:  # the imputers refuse these
            advice = "Replace the infinite values in the dataset first"
            if missing:
                advice += ", then fill the missing ones with a Simple Imputer"
        else:
            advice = "Fill them first, for example with a Simple Imputer"
        return f"{name} has {' and '.join(found)}. {advice}"
    return None
