"""What each output port in ``components.json`` refers to, by the port's ``key``.

The catalog offers several output groups per node ("X and y", "X only", …), but a
node's artifact only stores the values it produced, under group 0 (or as one bare
value).  This table maps every output onto those values, or onto one of the node's
own inputs for outputs such as the "X" of a fitter, which pass them through.

Connections name an output by its key.  The places in the artifact (``"0:0"``, ``"0:1"``, …)
are known only here and to the nodes that write them.
"""

from typing import NamedTuple

from app.core import catalog


class Stored(NamedTuple):
    """Values in the artifact; several places are returned together as a tuple."""

    keys: tuple[str, ...]


class Input(NamedTuple):
    """Whatever is connected to the node's input with this key."""

    key: str


_FIRST = Stored(("0:0",))

# By the node's ``type``.  A node that is not listed has one output: its result.
_OUTPUTS: dict[str, dict[str, Stored | Input]] = {
    "data_loader": {"X": _FIRST, "y": Stored(("0:1",))},
    "load_template": {"result": _FIRST},
    "train_test_split": {
        "x_train": _FIRST,
        "x_test": Stored(("0:1",)),
        "y_train": Stored(("0:2",)),
        "y_test": Stored(("0:3",)),
        "train_data": Stored(("0:0", "0:2")),  # (X train, y train)
        "test_data": Stored(("0:1", "0:3")),  # (X test, y test)
    },
    "splitter": {
        "data_1": _FIRST,
        "data_2": Stored(("0:1",)),
        "data_3": Stored(("0:2",)),
        "data_4": Stored(("0:3",)),
    },
    "fit_model": {"fitted_model": _FIRST, "X": Input("X"), "y": Input("y")},
    "fit_net": {"fitted_model": _FIRST, "X": Input("X"), "y": Input("y")},
    "predict": {"predictions": _FIRST, "fitted_model": Input("Fitted Model"), "X": Input("X")},
    "evaluate": {"evaluation_results": _FIRST, "model": Input("Model")},
    "fit_preprocessor": {"fitted_preprocessor": _FIRST, "data": Input("Data")},
    "transform": {
        "transformed_data": _FIRST,
        "fitted_preprocessor": Input("Fitted Preprocessor"),
    },
    "fit_transform": {"fitted_preprocessor": _FIRST, "transformed_data": Stored(("0:1",))},
    # Not in the catalog, as only what uses the subflow or the endpoint takes it.
    "subflow_output": {"Value": _FIRST},
    "inference_response": {"Value": _FIRST},
}


def resolve_output(node_name: str, key: str, params: dict | None = None) -> Stored | Input | None:
    """Where the output with this key is; None if the node has no such output."""
    if loaded := [p["key"] for p in catalog.loaded_outputs(node_name, params)]:
        return Stored((f"0:{loaded.index(key)}",)) if key in loaded else None
    item = catalog.component(node_name)
    if item is None:  # one the catalog no longer has still gives its result
        return _FIRST
    if item["type"] in _OUTPUTS:
        return _OUTPUTS[item["type"]].get(key)
    return _FIRST if key in catalog.output_keys(node_name) else None


def key_of(node_name: str, place: str, params: dict | None = None) -> str:
    """The key of the output that is kept at ``place`` in the artifact."""
    for index, port in enumerate(catalog.loaded_outputs(node_name, params)):
        if place == f"0:{index}":
            return port["key"]
    item = catalog.component(node_name) or {}
    for key, source in _OUTPUTS.get(item.get("type", ""), {}).items():
        if source == Stored((place,)):
            return key
    return next(iter(catalog.output_keys(node_name)), "")
