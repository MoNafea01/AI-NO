"""What an endpoint sends back for its rows."""

import json
from types import SimpleNamespace

import numpy as np
import pytest
from sklearn.cluster import KMeans
from sklearn.ensemble import RandomForestClassifier, RandomForestRegressor
from sklearn.preprocessing import OneHotEncoder
from sklearn.svm import SVC

from app.engine.exceptions import ValidationError
from app.services.inference.answer import Answerer

X = np.array([[0.0, 0.0], [0.1, 0.2], [5.0, 5.0], [5.1, 5.2]] * 5)
Y = np.array([0, 0, 1, 1] * 5)
COLUMNS = [{"name": "a", "type": "number"}, {"name": "b", "type": "number"}]


def _node(name, **more):
    node = {"id": name, "node_name": name, "params": {}, "in_ports": {}, "gui_meta": {}, **more}
    return SimpleNamespace(**node)


def _flow(trained, columns=COLUMNS, step="predictor", names=None):
    given = {
        "predictor": {"X": "inference_request:rows", "Fitted Model": "inference_trained:result"},
        "preprocessor_transformer": {
            "Data": "inference_request:rows",
            "Fitted Preprocessor": "inference_trained:result",
        },
    }[step]
    port = {"predictor": "predictions", "preprocessor_transformer": "transformed_data"}[step]
    nodes = [
        _node("inference_request", params={"columns": columns}),
        _node("inference_trained"),
        _node(step, in_ports=given),
        _node("inference_response", in_ports={"Value": f"{step}:{port}"}, params={"names": names}),
    ]
    return Answerer(nodes, lambda node: trained)


def _respond(*args, rows=((0, 0), (5, 5)), **kwargs):
    answers = _flow(*args, **kwargs).respond([list(r) if isinstance(r, tuple) else r for r in rows])
    return json.loads(json.dumps(answers, allow_nan=False))


@pytest.mark.parametrize("y", [Y, Y.astype(float)], ids=["int", "float"])
def test_a_classifier_with_probabilities(y):
    low, high = _respond(RandomForestClassifier(5, random_state=0).fit(X, y))
    assert (low["value"], high["value"]) == (0, 1) and isinstance(low["value"], int)
    assert low["probabilities"].keys() == {"0", "1"}
    assert low["probabilities"]["0"] > 0.5 > high["probabilities"]["0"]


def test_classes_with_names():
    names = np.array(["no", "yes"])[Y]
    assert _respond(SVC().fit(X, names)) == [{"value": "no"}, {"value": "yes"}]
    sure = _respond(RandomForestClassifier(5, random_state=0).fit(X, names))
    assert sure[1]["value"] == "yes" and sure[1]["probabilities"].keys() == {"no", "yes"}


def test_names_the_user_gave_to_classes():
    model = RandomForestClassifier(5, random_state=0).fit(X, Y)
    low, high = _respond(model, names={"0": " low ", "1": ""})
    assert (low["value"], low["name"]) == (0, "low")
    assert (high["value"], high["name"]) == (1, None)  # not named yet
    assert low["probabilities"].keys() == {"0", "1"}
    assert "name" not in _respond(model, names={"0": "", "1": ""})[0]
    assert _flow(model).classes == [0, 1]
    assert _flow(RandomForestRegressor(2).fit(X, Y)).classes is None
    many = _Network(loss="sparse_categorical_crossentropy", output_shape=(None, 3), gives=[])
    one = _Network(loss="binary_crossentropy", output_shape=(None, 1), gives=[])
    assert (_flow(many).classes, _flow(one).classes) == ([0, 1, 2], [0, 1])


def test_numbers_and_clusters():
    one = _respond(RandomForestRegressor(5, random_state=0).fit(X, Y * 10.0))
    assert [a["value"] for a in one] == [0.0, 10.0] and isinstance(one[0]["value"], float)
    two = _respond(RandomForestRegressor(5, random_state=0).fit(X, np.c_[Y, Y * 2.0]))
    assert [a["value"] for a in two] == [[0.0, 0.0], [1.0, 2.0]]
    low, high = _respond(KMeans(2, n_init=1, random_state=0).fit(X))
    assert {low["value"], high["value"]} == {0, 1}


class _Network(SimpleNamespace):
    def predict(self, x):
        return np.array(self.gives, dtype=np.float32)


@pytest.mark.parametrize(
    "loss, gives, want",
    [
        ("sparse_categorical_crossentropy", [[0.25, 0.75], [0.5, 0.25]],
         [(1, {"0": 0.25, "1": 0.75}), (0, {"0": 2 / 3, "1": 1 / 3})]),
        ("binary_crossentropy", [[0.25], [0.75]],
         [(0, {"0": 0.75, "1": 0.25}), (1, {"0": 0.25, "1": 0.75})]),
        ("binary_crossentropy", [[0.25, 0.5], [0.75, 0.5]], [([0.25, 0.5],), ([0.75, 0.5],)]),
        ("mean_squared_error", [[1.5], [2.0]], [(1.5,), (2.0,)]),
    ],
)  # fmt: skip
def test_what_a_network_gives_is_read_by_its_loss(loss, gives, want):
    for answer, (value, *chances) in zip(
        _respond(_Network(loss=loss, gives=gives)), want, strict=True
    ):
        assert answer["value"] == value
        assert ("probabilities" in answer) == bool(chances)
        if chances:
            assert answer["probabilities"] == pytest.approx(chances[0])


def test_a_flow_that_only_prepares_data():
    text = [{"name": "color", "type": "text"}]
    encoder = OneHotEncoder().fit(np.array([["red"], ["blue"]], dtype=object))  # sparse
    answers = _respond(encoder, text, "preprocessor_transformer", rows=[["red"], {"color": "blue"}])
    assert answers == [{"value": [0.0, 1.0]}, {"value": [1.0, 0.0]}]


@pytest.mark.parametrize(
    "row, problem",
    [
        ({"a": 1}, "Row 2: b is missing"),
        ({"a": 1, "b": 2, "c": 3}, "Row 2: there is no column c"),
        ({"a": 1, "b": "x"}, "Row 2: b must be a number"),
        ([1], "Row 2 needs 2 values"),
        (7, "Row 2 needs 2 values"),
        ({"a": 1, "b": None}, "X has 1 missing value"),
    ],
)
def test_rows_that_cannot_be_used(row, problem):
    with pytest.raises(ValidationError, match=problem):
        _respond(SVC().fit(X, Y), rows=[{"b": 0, "a": 0}, row])
