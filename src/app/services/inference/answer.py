"""Answers rows with an inference flow in memory: nothing is run, saved or looked up."""

import math
from collections.abc import Callable
from typing import Any

import numpy as np

from app.core import catalog
from app.engine.exceptions import ValidationError
from app.engine.finite import data_problem
from app.engine.lineage import PREDICTOR, STEPS, TRANSFORMER, Graph, title
from app.engine.model.predict import ModelPredictor
from app.engine.other.inference import as_table, columns_in
from app.engine.preprocessing.transform import PreprocessorTransformer
from app.engine.utils import model_input


def _transform(preprocessor: Any, data: Any, params: dict) -> Any:
    return PreprocessorTransformer(preprocessor, data).transform_data()


def _predict(model: Any, data: Any, params: dict) -> Any:
    return data_problem(model, data) or ModelPredictor(model, data).predict_model()


def _features(network: Any, data: Any, params: dict) -> Any:
    from app.engine.nets.network import as_network

    network = as_network(network)
    layer = params.get("layer") or "last_hidden"
    return data_problem(network, data) or network.features(model_input(network, data), layer)


# What the nodes of the same names do in a run.
_DOES = {TRANSFORMER: _transform, PREDICTOR: _predict, "feature_extractor": _features}
assert _DOES.keys() == STEPS.keys()


_ONE_OF_MANY = ("categorical_crossentropy", "sparse_categorical_crossentropy")


def _dense(data: Any) -> np.ndarray:
    return data.toarray() if hasattr(data, "toarray") else np.asarray(data)


def _plain(value: Any, is_class: bool = False) -> Any:
    """As JSON can have it. A class that is a number is a whole one, whatever it was kept as."""
    if isinstance(value, np.ndarray):
        flat = [_plain(v) for v in value.ravel()] if value.ndim < 2 else [_plain(v) for v in value]
        return flat[0] if len(flat) == 1 else flat
    value = value.item() if isinstance(value, np.generic) else value
    if isinstance(value, float):
        if not math.isfinite(value):
            return None
        if is_class and value.is_integer():
            return int(value)
    return value


def classes_of(model: Any) -> list | None:
    """What a model that classifies can answer; None if it gives numbers."""
    loss = getattr(model, "loss", None)
    if loss in _ONE_OF_MANY:
        return list(range(model.output_shape[-1]))
    if loss == "binary_crossentropy":
        return [0, 1] if model.output_shape[1:] == (1,) else None
    classes = getattr(model, "classes_", None)
    if isinstance(classes, np.ndarray):
        return [_plain(c, is_class=True) for c in classes]
    return None


def _chances(model: Any, given: Any, answers: np.ndarray) -> tuple[Any, np.ndarray] | None:
    """The classes and how likely each is, for a model that can say so."""
    loss = getattr(model, "loss", None)
    if loss in _ONE_OF_MANY:
        weights = answers.clip(1e-7)  # as its training read them
        return range(answers.shape[1]), weights / weights.sum(axis=1, keepdims=True)
    if loss == "binary_crossentropy" and answers.ndim == 2 and answers.shape[1] == 1:
        return range(2), np.hstack([1 - answers, answers])
    classes = getattr(model, "classes_", None)
    if isinstance(classes, np.ndarray) and hasattr(model, "predict_proba"):
        return classes, model.predict_proba(model_input(model, given))
    return None


def _predictions(model: Any, given: Any, answers: Any) -> list[dict]:
    answers = _dense(answers)
    chances = _chances(model, given, answers)
    if chances is None:
        has_classes = hasattr(model, "classes_")
        values = [_plain(a, has_classes) for a in answers]
        return [{"value": value} for value in values]
    classes, table = chances
    names = [_plain(c, is_class=True) for c in classes]
    # A network gives nothing but the probabilities.
    is_network = not hasattr(model, "classes_")
    values = [names[i] for i in table.argmax(axis=1)] if is_network else answers
    return [
        {
            "value": _plain(value, is_class=True),
            "probabilities": {str(n): _plain(p) for n, p in zip(names, row, strict=True)},
        }
        for value, row in zip(values, table, strict=True)
    ]


class Answerer:
    """The nodes from the Request to the Response, with what was trained loaded once.

    ``nodes`` are those of a canvas or of a published version. ``load`` gives what a Trained node holds.
    """

    def __init__(self, nodes: list, load: Callable[[Any], Any]):
        self.graph = Graph(nodes)
        response = next((n for n in nodes if n.node_name == catalog.RESPONSE), None)
        if response is None:
            raise ValidationError(["Add a Response, and connect the answer to it"])
        way = list(self.graph.back(self.graph.input(response, "Value")))
        steps, start = way[:-1], way[-1]
        if start.node.node_name != catalog.REQUEST:
            raise ValidationError(["The Request does not lead to the Response. Connect them"])
        self.request = start.node
        self.columns = columns_in(self.request.params or {})
        # What the user calls the classes. One that is not filled in yet has no name.
        given = (response.params or {}).get("names")
        given = given if isinstance(given, dict) else {}
        self.names = {k: v.strip() for k, v in given.items() if isinstance(v, str) and v.strip()}
        held: dict[str, Any] = {}
        self.steps = []  # (the node, the Trained node it uses, what that holds), in order
        for passed in reversed(steps):
            source, _ = self.graph.source(passed.trained)
            if source.id not in held:
                held[source.id] = load(source)
            self.steps.append((passed.node, source, held[source.id]))
        self.used = {start.node.id, response.id}
        self.used |= {n.id for node, source, _ in self.steps for n in (node, source)}

    def answer(self, rows: list[list]) -> np.ndarray:
        """One answer for each row, or a ``ValidationError`` that says what is wrong."""
        return self._follow(rows)[1]

    def respond(self, rows: list) -> list[dict]:
        """What a program gets back. A row can also be ``{column: value}``."""
        given, answers = self._follow([self._row(n, row) for n, row in enumerate(rows, start=1)])
        if self.steps:
            node, _, trained = self.steps[-1]
            if node.node_name == PREDICTOR:
                made = _predictions(trained, given, answers)
                if self.names:
                    # Next to the class: naming one must not break the programs that read it.
                    made = [
                        {"value": a["value"], "name": self.names.get(str(a["value"])), **a}
                        for a in made
                    ]
                return made
        return [{"value": _plain(answer)} for answer in _dense(answers)]

    @property
    def classes(self) -> list | None:
        """What the answers can be, if a model that classifies gives them."""
        node, _, trained = self.steps[-1] if self.steps else (None, None, None)
        return classes_of(trained) if node and node.node_name == PREDICTOR else None

    def _row(self, number: int, row: Any) -> Any:
        if not isinstance(row, dict):
            return row
        names = [c["name"] for c in self.columns]
        if unknown := [name for name in row if name not in names]:
            raise ValidationError([f"Row {number}: there is no column {unknown[0]}"])
        if missing := [name for name in names if name not in row]:
            raise ValidationError([f"Row {number}: {missing[0]} is missing"])
        return [row[name] for name in names]

    def _follow(self, rows: list[list]) -> tuple[Any, Any]:
        """What the last step was given, and what it made of it."""
        given = data = as_table(self.columns, rows)
        for node, _, trained in self.steps:
            given = data
            try:
                data = _DOES[node.node_name](trained, data, node.params or {})
            except Exception as e:
                data = str(e)
            if isinstance(data, str):  # how these say what went wrong
                raise ValidationError([f"{title(node)}: {data}"])
        return given, data
