"""What data went through on its way to a node: followed back over the connections.

"Create inference flow" copies that way, a saved model remembers it (``trained_on``), and
publishing compares the two.
"""

import logging
import math
from collections import Counter
from collections.abc import Iterator
from typing import Any, NamedTuple

from app.core import catalog
from app.core.lazy import lazy
from app.core.ports import ref_node_id
from app.db.sql.models.node import Node

from .columns import class_names_of
from .configs.ports import Input, resolve_output
from .dag import find_downstream
from .exceptions import TorchMissingError, ValidationError
from .repositories.db import get_sync_session
from .repositories.execution import EnginePersistence

joblib = lazy("joblib")
np = lazy("numpy")
logger = logging.getLogger(__name__)

_MOST_CLASSES = 100

PREDICTOR, TRANSFORMER = "predictor", "preprocessor_transformer"
SPLIT, FIT_TRANSFORM = "train_test_splitter", "fit_transform_preprocessor"
MODEL, PREPROCESSOR = "Fitted Model", "Fitted Preprocessor"

# Nodes that a request goes through too: the input for what was trained, and the one for data.
STEPS = {
    PREDICTOR: (MODEL, "X"),
    "feature_extractor": (MODEL, "X"),
    TRANSFORMER: (PREPROCESSOR, "Data"),
}
# Nodes that train: what they train, and the data they do it with.
TRAINERS = {
    "model_fitter": ("Model", "X"),
    "nn_fitter": ("model", "X"),
    "preprocessor_fitter": (PREPROCESSOR, "Data"),
    FIT_TRANSFORM: (PREPROCESSOR, "Data"),
}
COMPILER = "model_compiler"
PORTS = (catalog.SUBFLOW_INPUT, catalog.SUBFLOW_OUTPUT)
_STARTS = (catalog.DATA_LOADER, catalog.RESULT_LOADER, catalog.REQUEST)


def title(node) -> str:
    return catalog.title(node.node_name, (node.gui_meta or {}).get("displayed_name"))


class Passed(NamedTuple):
    """A node on the way back."""

    what: str  # "step", "split", "start" (where the data comes from) or "unknown" (the end too)
    node: Any
    ref: str  # its output that the data left by
    trained: str = ""  # of a step: the output that gives what it works with


class Graph:
    """The nodes of a project, or of a published version, by their connections."""

    def __init__(self, nodes: list):
        self.nodes = {n.id: n for n in nodes}
        self.parents = {
            n.id: {ref_node_id(r) for r in (n.in_ports or {}).values() if r} for n in nodes
        }

    def input(self, node, key: str) -> str:
        if ref := (node.in_ports or {}).get(key):
            return ref
        name = (catalog.input_port(node.node_name, key) or {}).get("name") or key
        raise ValidationError([f"Connect {name.replace('_', ' ')} of {title(node)} first"])

    def source(self, ref: str) -> tuple[Any, str]:
        """The node that made this output, behind what only hands it on."""
        for _ in range(2 * len(self.nodes) + 1):
            node = self.nodes.get(ref_node_id(ref))
            if node is None:
                break
            key = ref.partition(":")[2]
            source = resolve_output(node.node_name, key, node.params)
            if node.node_name in PORTS:
                ref = self.input(node, "Value")
            elif isinstance(source, Input):
                ref = self.input(node, source.key)
            else:
                return node, key
        raise ValidationError(["A connection leads nowhere. Connect it again"])

    def behind(self, node_ids) -> set[str]:
        """These nodes, and all that they depend on."""
        return find_downstream(self.parents, list(node_ids))

    def not_run(self, node) -> Any | None:
        """A node whose change is not in the result of ``node`` yet, if there is one."""
        behind = self.behind([node.id])
        # A subflow's ports only hand on, so a result does not depend on them.
        waiting = (
            n
            for n in self.nodes.values()
            if n.id in behind and n.node_name not in PORTS and n.status != "completed"
        )
        return next(waiting, None)

    def back(self, ref: str) -> Iterator[Passed]:
        """What this data went through, the last first."""
        for _ in range(len(self.nodes) + 1):
            node, key = self.source(ref)
            here = f"{node.id}:{key}"
            if node.node_name in STEPS:
                wanted, data = STEPS[node.node_name]
                yield Passed("step", node, here, self.input(node, wanted))
                ref = self.input(node, data)
            elif node.node_name == FIT_TRANSFORM and key == "transformed_data":
                yield Passed("step", node, here, f"{node.id}:fitted_preprocessor")
                ref = self.input(node, "Data")
            elif node.node_name == SPLIT and key in ("x_train", "x_test"):
                yield Passed("split", node, here)
                ref = self.input(node, "X")
            else:
                yield Passed("start" if node.node_name in _STARTS else "unknown", node, here)
                return


# ── What a saved model was trained on ─────────────────────────────────


def _plain(value: Any) -> Any:
    """``value`` without what differs from one version of a library to the next."""
    if hasattr(value, "state") and hasattr(value, "layers"):  # a network
        return _plain(value.state())
    if hasattr(value, "detach"):  # a tensor
        return value.detach().cpu().numpy()
    if hasattr(value, "get_params"):
        return type(value).__name__, _plain(vars(value))
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_plain(v) for v in value]
    return value


def fingerprint(trained: Any) -> str:
    """The same for two copies of one trained model or preprocessor, and for no other."""
    return joblib.hash(_plain(trained))


def trained_on(ref: str, project_id: str) -> dict | None:
    """What the data of a model or preprocessor went through before it was trained, in order.

    ``{"steps": [{name, node_name, fingerprint}], "whole": bool}``, with the node that does the same in an
    inference flow; not ``whole`` if the way back
    ends at a node that is not understood, such as a Joiner.  Also ``classes``, the names of the
    classes 0, 1, … if the data had them, ``answers``, how often a model saw each answer, and
    ``seen``, which rows it learned from: see ``seen.py``.  None if nothing is known.
    """
    from .repositories import saved

    with get_sync_session() as session:
        graph = Graph(session.query(Node).filter_by(project_id=project_id).all())
    try:
        node, _ = graph.source(ref)
        if node.node_name == catalog.RESULT_LOADER:
            row = saved.find(project_id, node.params)
            return row.trained_on if row else None
        if node.node_name not in TRAINERS or graph.not_run(node):
            return None
        way = list(graph.back(graph.input(node, TRAINERS[node.node_name][1])))
        steps = []
        for passed in reversed(way):
            if passed.what == "step":
                used, key = graph.source(passed.trained)
                value = EnginePersistence.load_output(f"{used.id}:{key}", project_id)
                steps.append(
                    {
                        "name": name_of(graph, used),
                        "node_name": TRANSFORMER
                        if passed.node.node_name == FIT_TRANSFORM
                        else passed.node.node_name,
                        "fingerprint": fingerprint(value),
                    }
                )
        known = {"steps": steps, "whole": way[-1].what == "start"}
        target = (node.in_ports or {}).get("y")
        if target and (classes := class_names_of(target, project_id)):
            known["classes"] = classes
        is_model = TRAINERS[node.node_name][0] != PREPROCESSOR
        if target and is_model and (answers := _answers(target, project_id)):
            known["answers"] = answers
        if is_model and (seen := _seen(graph, node, project_id)):
            known["seen"] = seen
        return known
    except TorchMissingError:
        raise  # tried again where there is PyTorch
    except Exception:  # not a reason to refuse saving
        logger.warning("Could not tell what %s was trained on", ref, exc_info=True)
        return None


def _answers(target: str, project_id: str) -> dict | None:
    """Of the rows of this target: ``classes``, how many have each value, and ``mean``, if it has numbers."""
    try:
        return count_answers(EnginePersistence.load_output(target, project_id))
    except Exception:  # the rest is still worth knowing
        logger.warning("Could not count the answers of %s", target, exc_info=True)
        return None


def count_answers(target: Any) -> dict | None:
    values = np.asarray(target)
    if values.ndim == 2 and values.shape[1] == 1:
        values = values.ravel()
    elif values.ndim == 2 and (values.sum(axis=1) == 1).all() and np.isin(values, (0, 1)).all():
        values = values.argmax(axis=1)  # one column for each class
    if values.ndim != 1 or not len(values):
        return None
    counted = Counter(values.tolist())
    known: dict[str, Any] = {}
    if all(isinstance(v, int | float) and math.isfinite(v) for v in counted):
        known["mean"] = sum(v * n for v, n in counted.items()) / len(values)
    # As answers are given: a class that is a number is a whole one.
    if all(not isinstance(v, float) or v.is_integer() for v in counted):
        if len(counted) <= _MOST_CLASSES:
            known["classes"] = {
                str(int(v) if isinstance(v, float) else v): n for v, n in counted.items()
            }
    return known or None


def _marks(graph: Graph, node, project_id: str):
    """The fingerprint of each row that a model was fitted on, or None if that cannot be told."""
    from . import seen
    from .other.train_test_split import is_random, split_rows

    way = list(graph.back(graph.input(node, TRAINERS[node.node_name][1])))
    splits = [p for p in reversed(way) if p.what == "split"]
    if way[-1].what != "start" or any(is_random(p.node.params or {}) for p in splits):
        return None
    marks = seen.of_rows(way[-1].node, way[-1].ref, project_id)
    if marks is None:
        return None
    for split in splits:
        train, test = split_rows(len(marks), split.node.params or {})
        marks = marks[train if split.ref.endswith(":x_train") else test]
    if node.node_name != "nn_fitter":
        return marks

    # A network that was trained before goes on from there.
    before, _ = graph.source(graph.input(node, "model"))
    while before.node_name == COMPILER:
        before, _ = graph.source(graph.input(before, "model"))
    if before.node_name in TRAINERS:
        earlier = _marks(graph, before, project_id)
    elif before.node_name == catalog.RESULT_LOADER:
        from .repositories import saved

        row = saved.find(project_id, before.params)
        if row and row.port_type != "fitted_model":
            return marks
        earlier = seen.read(((row.trained_on if row else None) or {}).get("seen"))
    else:
        return marks
    return None if earlier is None else np.concatenate([marks, earlier])


def _seen(graph: Graph, node, project_id: str) -> str | None:
    from . import seen

    try:
        marks = _marks(graph, node, project_id)
        return None if marks is None else seen.keep(marks)
    except TorchMissingError:
        raise
    except Exception:  # the rest is still worth knowing
        logger.warning("Could not tell which rows %s was trained on", node.id, exc_info=True)
        return None


def name_of(graph: Graph, node) -> str:
    """What to call the result of a node that trains: after what it trained."""
    if node.node_name not in TRAINERS:
        return title(node)
    trained, _ = graph.source(graph.input(node, TRAINERS[node.node_name][0]))
    if trained.node_name == COMPILER:  # it only prepares the network, which is what has a name
        trained, _ = graph.source(graph.input(trained, "model"))
    name = title(trained)
    return "Neural network" if name == catalog.title(catalog.NETWORK) else name
