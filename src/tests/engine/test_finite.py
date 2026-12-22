"""NaN and infinite values in the data given to a model."""

import numpy as np
import pandas as pd
import pytest
from scipy import sparse
from sklearn.ensemble import BaggingClassifier, RandomForestClassifier
from sklearn.linear_model import LogisticRegression

from app.engine.finite import count_bad, data_problem

NAN, INF = float("nan"), float("inf")


@pytest.mark.parametrize(
    "data, expected",
    [
        (None, (0, 0)),
        (np.arange(6).reshape(2, 3), (0, 0)),
        (np.array([[1.0, NAN], [INF, -INF]]), (1, 2)),
        (np.array([1.0, NAN], dtype=np.float32), (1, 0)),
        (np.array([["a", NAN], [None, INF], ["nan", "inf"]], dtype=object), (2, 1)),
        (np.array(["setosa", "nan"]), (0, 0)),  # text, not a missing number
        (pd.DataFrame({"a": [1, 2], "b": [NAN, 1.0], "c": ["x", None]}), (2, 0)),
        (pd.Series([1.0, INF]), (0, 1)),
        (sparse.csr_matrix(np.array([[0.0, NAN], [1.0, 0.0]])), (1, 0)),
        ((np.array([1.0]), [INF, 2.0]), (0, 1)),
        (NAN, (1, 0)),
        (0.93, (0, 0)),
        ("a message", (0, 0)),
    ],
)
def test_bad_values_are_counted(data, expected):
    assert count_bad(data) == expected


def test_the_message_says_what_to_do():
    model = LogisticRegression()
    assert data_problem(model, X=np.ones((2, 2)), y=np.array(["a", "b"])) is None
    missing = data_problem(model, X=np.array([[NAN, 1.0]]), y=np.array([1]))
    assert missing.startswith("X has 1 missing value (NaN)") and "Simple Imputer" in missing
    # The imputer refuses infinite values, and does not fill y.
    infinite = data_problem(model, X=np.array([[INF, -INF]]))
    assert infinite.startswith("X has 2 infinite values") and "Imputer" not in infinite
    target = data_problem(model, X=np.ones((2, 2)), y=np.array([NAN, 1.0]))
    assert target.startswith("y has 1 missing value (NaN)") and "rows" in target


@pytest.mark.parametrize("model", [RandomForestClassifier(), BaggingClassifier()])
def test_models_that_handle_missing_values_get_them(model):
    X = np.array([[NAN, 1.0], [2.0, 3.0]])  # noqa: N806
    assert data_problem(model, X=X, y=np.array([0, 1])) is None
    model.fit(X, [0, 1])  # what the exception relies on
    assert "infinite" in data_problem(model, X=np.array([[NAN, INF]]))
    assert data_problem(model, X=X, y=np.array([NAN, 1.0])).startswith("y has")


def test_a_network_does_not_get_missing_values():
    assert "Simple Imputer" in data_problem(object(), X=np.array([[NAN]]))
