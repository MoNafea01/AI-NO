"""What each output port in ``components.json`` refers to.

The catalog offers several output groups per node ("X and y", "X only", …), but a
node's artifact only stores the values it produced, under group 0 (or as one bare
value).  This table maps every other group onto those values, or onto one of the
node's own inputs for groups such as "Model and Data" that pass them through.
"""

from typing import NamedTuple


class Stored(NamedTuple):
    """Values in the artifact; several keys are returned together as a tuple."""

    keys: tuple[str, ...]


class Input(NamedTuple):
    """Whatever is connected to this input port of the node."""

    name: str


_ALIASES: dict[str, dict[str, Stored | Input]] = {
    "data_loader": {
        "0:1": Stored(("0:1",)),
        "1:0": Stored(("0:0",)),
        "2:0": Stored(("0:1",)),
    },
    "train_test_split": {
        "0:1": Stored(("0:1",)),
        "0:2": Stored(("0:2",)),
        "0:3": Stored(("0:3",)),
        "1:0": Stored(("0:0", "0:2")),  # train_data = (X train, y train)
        "1:1": Stored(("0:1", "0:3")),  # test_data = (X test, y test)
        "2:0": Stored(("0:0",)),
        "2:1": Stored(("0:1",)),
        "3:0": Stored(("0:2",)),
        "3:1": Stored(("0:3",)),
    },
    "splitter": {
        "0:1": Stored(("0:1",)),
        "1:0": Stored(("0:0",)),
        "1:1": Stored(("0:1",)),
        "1:2": Stored(("0:2",)),
        "1:3": Stored(("0:3",)),
        "2:0": Stored(("0:0",)),
        "3:0": Stored(("0:1",)),
        "4:0": Stored(("0:2",)),
        "5:0": Stored(("0:3",)),
    },
    "fit_transform": {"0:1": Stored(("0:1",))},
    "fit_model": {"1:0": Stored(("0:0",)), "1:1": Input("X"), "1:2": Input("y")},
    "fit_net": {"1:0": Stored(("0:0",)), "1:1": Input("X"), "1:2": Input("y")},
    "predict": {"1:0": Input("Fitted Model"), "1:1": Input("X"), "1:2": Stored(("0:0",))},
    "evaluate": {"1:0": Input("Model"), "1:1": Stored(("0:0",))},
    "fit_preprocessor": {"1:0": Stored(("0:0",)), "1:1": Input("Data")},
    "transform": {"1:0": Input("Fitted Preprocessor"), "1:1": Stored(("0:0",))},
    "load_template": {"1:0": Stored(("0:0",))},
}


def resolve_output(node_type: str, port: str) -> Stored | Input | None:
    """Translate ``"group:port"``; None if the node has no such output."""
    if port == "0:0":
        return Stored(("0:0",))
    return _ALIASES.get(node_type, {}).get(port)
