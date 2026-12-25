"""Answers rows with an inference flow in memory: nothing is run, saved or looked up."""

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
        data = as_table(self.columns, rows)
        for node, _, trained in self.steps:
            try:
                data = _DOES[node.node_name](trained, data, node.params or {})
            except Exception as e:
                data = str(e)
            if isinstance(data, str):  # how these say what went wrong
                raise ValidationError([f"{title(node)}: {data}"])
        return data
