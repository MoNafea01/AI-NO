"""The part of the training data that a model did not see: what a Train Test Splitter kept apart.

The flow asks for the data as it was loaded, but a preprocessor can come before the splitter. So
the rows are found again by splitting their numbers in the same way, and taken from the start.
"""

from typing import Any, NamedTuple

import numpy as np

from app.core.ports import ref_node_id
from app.db.sql.models.node import Node
from app.db.sql.models.project import Project
from app.engine import seen as fingerprints
from app.engine.columns import class_names_of
from app.engine.exceptions import ValidationError
from app.engine.lineage import SPLIT, TRAINERS, Graph, fingerprint, title
from app.engine.other.train_test_split import split_rows
from app.engine.repositories.db import get_sync_session
from app.engine.repositories.execution import EnginePersistence

from .answer import Answerer

_COMPARED = 50


class HeldOut(NamedTuple):
    data: np.ndarray  # all of it, as it was loaded
    answers: list  # of all rows, as the user calls them
    rows: np.ndarray  # the numbers of those that were kept apart
    marks: np.ndarray | None  # the fingerprint of each image, if there was a file of it


def _training(flow_id: str, source) -> tuple[Graph, Node, str]:
    """The nodes that trained the model of a Trained node, the one that did, and its project."""
    ref = (source.params or {}).get("source") or ""
    with get_sync_session() as session:
        owner = session.query(Project.user_id).filter_by(id=flow_id).scalar_subquery()
        node = (
            session.query(Node)
            .join(Project, Project.id == Node.project_id)
            .filter(Node.id == ref_node_id(ref), Project.user_id == owner)
            .first()
            if ref
            else None
        )
        if node is None:
            raise ValidationError(
                [
                    f"AI-NO does not know which training {title(source)} comes from, or it was deleted"
                ]
            )
        nodes = session.query(Node).filter_by(project_id=node.project_id).all()
    graph = Graph(nodes)
    if node.node_name not in TRAINERS:
        raise ValidationError([f"{title(node)} did not train the model, so its data is not known"])
    if other := graph.not_run(node):
        raise ValidationError(
            [f"{title(other)} has changed or has not run. Run the training first"]
        )
    return graph, node, node.project_id


def _splits_of(graph: Graph, ref: str) -> tuple[list[tuple[Node, str]], str]:
    """The splitters that these answers went through, the last first, and where they come from."""
    found = []
    for _ in range(len(graph.nodes) + 1):
        node, key = graph.source(ref)
        if node.node_name != SPLIT or not key.startswith("y_"):
            break
        found.append((node, key.removeprefix("y_")))
        ref = graph.input(node, "y")
    return found, ref


def _same(a: np.ndarray, b: np.ndarray) -> bool:
    """With missing values, and with text."""
    if a.shape != b.shape:
        return False
    a, b = a.reshape(len(a), -1), b.reshape(len(b), -1)
    return all(x == y or (x != x and y != y) for x, y in zip(a.flat, b.flat, strict=True))


def _called(value: Any, names: list[str] | None) -> Any:
    value = value.item() if hasattr(value, "item") else value
    if names and isinstance(value, int | float) and value == value:
        if float(value).is_integer() and 0 <= value < len(names):
            return names[int(value)]
    return value


def held_out(flow_id: str, answerer: Answerer) -> HeldOut:
    """What the model that answers did not see in its training, or a ``ValidationError``."""
    if not answerer.steps:
        raise ValidationError(["This flow has no model"])
    _, source, model = answerer.steps[-1]
    graph, trainer, project_id = _training(flow_id, source)
    _, data_key = TRAINERS[trainer.node_name]
    if "y" not in (trainer.in_ports or {}):
        raise ValidationError([f"{title(trainer)} was trained without answers"])

    way = list(graph.back(graph.input(trainer, data_key)))
    splits = [
        (p.node, p.ref.partition(":")[2].removeprefix("x_")) for p in way if p.what == "split"
    ]
    if not splits:
        raise ValidationError(
            ["The model was trained on all of its data. Split it with a Train Test Splitter first"]
        )
    if way[-1].what != "start":
        raise ValidationError(
            [f"The data comes from {title(way[-1].node)}, which a request does not go through"]
        )
    answers_of, answers_ref = _splits_of(graph, graph.input(trainer, "y"))
    if [(n.id, part) for n, part in answers_of] != [(n.id, part) for n, part in splits]:
        raise ValidationError(["X and y of the training do not come from the same splitters"])

    current = EnginePersistence.load_output(source.params["source"], project_id)
    if fingerprint(current) != fingerprint(model):
        raise ValidationError(
            [
                "The workflow was trained again since. Update this flow from it first, or the model "
                "may have seen those examples"
            ]
        )

    data = np.asarray(EnginePersistence.load_output(way[-1].ref, project_id))
    answers = np.asarray(EnginePersistence.load_output(answers_ref, project_id))
    if data.ndim == 1:
        data = data.reshape(-1, 1)
    if answers.ndim == 2 and answers.shape[1] == 1:
        answers = answers.ravel()
    if answers.ndim != 1 or len(answers) != len(data):
        raise ValidationError(["The training data does not have one answer for each row"])

    # The first splitter: what it kept apart was seen by nothing after it.
    split, seen = splits[-1]
    parts = dict(zip(("train", "test"), split_rows(len(data), split.params or {}), strict=True))
    part = "test" if seen == "train" else "train"
    rows = parts[part]
    some = rows[:_COMPARED]
    given = np.asarray(EnginePersistence.load_output(graph.input(split, "X"), project_id))
    kept = np.asarray(EnginePersistence.load_output(f"{split.id}:x_{part}", project_id))
    if (
        len(given) != len(data)
        or len(kept) != len(rows)
        or not _same(given[some], kept[: len(some)])
    ):
        raise ValidationError(
            [
                f"{title(split)} splits in another way each time. Set its random state to a number, "
                "run the training and update this flow"
            ]
        )
    names = class_names_of(answers_ref, project_id)
    marks = fingerprints.of_images(way[-1].node, project_id) if data.ndim == 4 else None
    return HeldOut(data, [_called(a, names) for a in answers], rows, marks)
