"""What a trained result is called."""

from types import SimpleNamespace

import pytest

from app.engine.lineage import Graph, name_of


def _node(id, node_name, called=None, **in_ports):
    return SimpleNamespace(
        id=id,
        node_name=node_name,
        params={},
        gui_meta={"displayed_name": called} if called else {},
        in_ports=in_ports,
        status="completed",
    )


@pytest.mark.parametrize(
    "network, compiler, name",
    [
        (None, None, "Neural network"),
        (None, "Compile", "Neural network"),
        ("Garbage network", "Compile", "Garbage network"),
    ],
)
def test_a_network_is_not_called_after_its_compiler(network, compiler, name):
    fit = _node("f", "nn_fitter", "Train the network", model="c:compiled_model", X="d:X")
    compiled = _node("c", "model_compiler", compiler, model="n:model")
    graph = Graph([_node("n", "sequential_model", network), compiled, fit])
    assert name_of(graph, fit) == name


def test_a_model_is_called_after_what_was_trained():
    fit = _node("f", "model_fitter", "Train", Model="m:model", X="d:X")
    assert name_of(Graph([_node("m", "svc", "My SVC"), fit]), fit) == "My SVC"
