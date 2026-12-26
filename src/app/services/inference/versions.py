"""The published versions of an inference flow: how each does with its examples, and going back to one.

A version and an example never change, so what one answered to the other is kept in the version
(``tried``): only examples that are new have to be tried.
"""

import hashlib
import os
import shutil
from collections import Counter
from datetime import datetime, timezone
from types import SimpleNamespace

from app.core import catalog
from app.core.ids import new_id
from app.core.ports import ref_node_id
from app.core.storage import versions_dir
from app.db.sql.models.inference_version import InferenceVersion
from app.db.sql.models.project import Project
from app.db.sql.models.saved_node import SavedNode
from app.engine import seen
from app.engine.exceptions import ConfigurationError, EngineError, SavedNodeError
from app.engine.lineage import MODEL, PREDICTOR, PREPROCESSOR, Graph
from app.engine.repositories import formats, saved
from app.engine.repositories.db import get_sync_session

from . import examples
from .answer import Answerer


def version_dir(version: InferenceVersion) -> str:
    return os.path.join(versions_dir(version.project_id), version.id)


def opened(version: InferenceVersion) -> Answerer:
    """A published version, ready to answer."""

    def load(node):
        return formats.read_file(os.path.join(version_dir(version), node.file))[0]

    return Answerer([SimpleNamespace(**{"file": None, **n}) for n in version.nodes], load)


def find(session, flow_id: str, number: int) -> InferenceVersion:
    found = session.query(InferenceVersion).filter_by(project_id=flow_id, number=number).first()
    if found is None:
        raise SavedNodeError(f"There is no version {number}")
    return found


# ── With the examples ──


def _mark(mine: list) -> str:
    return hashlib.sha256(" ".join(e.id for e in mine).encode()).hexdigest()


def result(version: InferenceVersion, mine: list) -> dict:
    """``score`` or ``problem`` with these examples; ``untried`` if it has yet to be tried."""
    known = version.tried or {}
    answers = known.get("answers") or {}
    if not mine:
        return {}
    if all(e.id in answers for e in mine):
        return {"score": examples.score([answers[e.id] for e in mine])}
    if known.get("problem") and known.get("with") == _mark(mine):
        return {"problem": known["problem"]}
    return {"untried": True}


def _keep(version: InferenceVersion, tried: dict) -> None:
    with get_sync_session() as session:
        if row := session.get(InferenceVersion, version.id):  # not deleted meanwhile
            row.tried = version.tried = tried
            session.commit()


def judged(version: InferenceVersion, mine: list) -> list[dict]:
    """What ``examples.judge`` says of each, from what is kept as far as possible."""
    answers = (version.tried or {}).get("answers") or {}
    if new := [e for e in mine if e.id not in answers]:
        try:
            made = examples.judge(opened(version), new)
        except ConfigurationError:  # no PyTorch
            raise
        except (EngineError, OSError) as e:
            _keep(version, {"answers": answers, "problem": str(e), "with": _mark(mine)})
            raise
        answers = answers | {e.id: j for e, j in zip(new, made, strict=True)}
        _keep(version, {"answers": {e.id: answers[e.id] for e in mine}})
    return [answers[e.id] for e in mine]


def try_version(flow_id: str, number: int) -> None:
    """Try it with the examples it has not seen; ``result`` then says how it did."""
    with get_sync_session() as session:
        version = find(session, flow_id, number)
    try:
        judged(version, examples.of_flow(flow_id))
    except ConfigurationError:
        raise
    except (EngineError, OSError):
        pass  # it is kept as the ``problem``


# ── Which examples it was trained on ──


def seen_by(nodes: list[dict], mine: list) -> set[str] | None:
    """The ids of the examples that the models of a version learned from; None if it is not known."""
    learned, whole = [], False
    for node in nodes:
        for key, ref in node["in_ports"].items():
            if key != MODEL:
                continue
            holder = next((n for n in nodes if n["id"] == ref_node_id(ref)), {})
            about = (holder.get("saved") or {}).get("trained_on") or {}
            marks = seen.read(about.get("seen"))
            if marks is not None:
                learned.append(marks)
            elif node["node_name"] == PREDICTOR:  # another one may only have prepared the data
                return None
            whole = whole or node["node_name"] == PREDICTOR
    request = next(n for n in nodes if n["node_name"] == catalog.REQUEST)
    if not whole:
        return None
    return examples.seen_in(learned, mine, request["params"]["columns"])


def answers_learned(nodes: list[dict]) -> dict | None:
    """The answers in the training of the model that answers, see ``lineage.count_answers``.

    The classes are called as the flow calls them. None for what was saved before AI-NO kept this.
    """
    graph = Graph([SimpleNamespace(**{"saved": None, **n}) for n in nodes])
    response = next(n for n in graph.nodes.values() if n.node_name == catalog.RESPONSE)
    node, _ = graph.source(graph.input(response, "Value"))
    if node.node_name != PREDICTOR:
        return None
    source, _ = graph.source(graph.input(node, MODEL))
    known = ((source.saved or {}).get("trained_on") or {}).get("answers")
    if not known:
        return None
    given = (response.params or {}).get("names")
    names = {k: str(v or "").strip() for k, v in given.items()} if isinstance(given, dict) else {}
    classes = Counter()
    for value, rows in (known.get("classes") or {}).items():
        classes[(names.get(value) or value)[:100]] += rows
    return {"classes": dict(classes), "mean": known.get("mean")}


def results(versions: list[InferenceVersion], mine: list) -> list[dict]:
    """``result`` of each, and how many of the examples were ``seen`` in its training.

    If any were, ``unseen`` is the score with those that none of the versions has seen.
    """
    found = [result(v, mine) for v in versions]
    known = [seen_by(v.nodes, mine) if "score" in r else None for v, r in zip(versions, found)]
    everything = set().union(*(k for k in known if k is not None))
    rest = [e for e in mine if e.id not in everything]
    for version, made, was in zip(versions, found, known, strict=True):
        if was is None:
            continue
        made["seen"] = len(was)
        if everything and rest:
            answers = version.tried["answers"]
            made["unseen"] = examples.score([answers[e.id] for e in rest])
    return found


# ── What was trained ──


def _facts(session, node: dict, format: str) -> dict:
    """What is known of a trained result in a version. Those from before 0.8.0 did not keep it."""
    if kept := node.get("saved"):
        return kept
    saved_id = node["params"].get("saved_id")
    row = session.get(SavedNode, saved_id) if saved_id else None
    if row and row.saved_at.isoformat() == node.get("saved_at"):
        return {"node_name": row.node_name, "params": row.params, "trained_on": row.trained_on}
    maker = "nn_fitter" if format == "pth" else "model_fitter"
    return {"node_name": maker, "params": {}, "trained_on": None}


def _port_type(nodes: list[dict], holder: str) -> str:
    """By what it is connected to: a version only has nodes that are used."""
    keys = {k for n in nodes for k, ref in n["in_ports"].items() if ref_node_id(ref) == holder}
    return "fitted_preprocessor" if PREPROCESSOR in keys else "fitted_model"


def trained_nodes(version: InferenceVersion) -> list[dict]:
    return [n for n in version.nodes if n["node_name"] == catalog.TRAINED]


def name_of(node: dict) -> str:
    return catalog.title(node["node_name"], node["gui_meta"].get("displayed_name"))


def as_saved(session, version, node: dict, names: set[str], project_id: str, user_id: str):
    """``(the file in the version, a new saved result for it)``. Its name is added to ``names``."""
    format = formats.extension(node["file"])
    called = title = name_of(node)
    i = 2
    while called in names:
        called, i = f"{title[:245]} {i}", i + 1
    names.add(called)
    row = SavedNode(
        id=new_id(),
        user_id=user_id,
        project_id=project_id,
        name=called,
        description="",
        kind="model",
        port_type=_port_type(version.nodes, node["id"]),
        format=format,
        saved_at=datetime.now(timezone.utc),
        **_facts(session, node, format),
    )
    return os.path.join(version_dir(version), node["file"]), row


def copy_files(files: list[tuple[str, str]]) -> None:
    for source, target in files:
        formats.written(target, lambda part, source=source: shutil.copyfile(source, part))


def _there(session, user_id: str) -> dict[str, str]:
    """The user's saved results by when they were saved, which tells one from all others."""
    rows = session.query(SavedNode).filter_by(user_id=user_id)
    return {r.saved_at.isoformat(): r.id for r in rows if os.path.isfile(saved.file_of(r))}


def take(flow_id: str, number: int, node_id: str | None = None) -> dict[str, str]:
    """Make what the Trained nodes of a version hold, or one of them, saved results of the flow.

    Returns their ids by node.  One that is still there as it was is not copied again.
    """
    with get_sync_session() as session:
        version = find(session, flow_id, number)
        user_id = session.get(Project, flow_id).user_id
        there = _there(session, user_id)
        rows = session.query(SavedNode.name).filter_by(project_id=flow_id, workflow_id=None)
        names = {name for (name,) in rows}
        made, files = {}, []
        for node in trained_nodes(version):
            if node_id not in (None, node["id"]):
                continue
            if node["saved_at"] not in there:
                source, row = as_saved(session, version, node, names, flow_id, user_id)
                row.saved_at = datetime.fromisoformat(node["saved_at"])  # it is the same one
                session.add(row)
                files.append((source, saved.file_of(row)))
                there[node["saved_at"]] = row.id
            made[node["id"]] = there[node["saved_at"]]
        if not made and node_id:
            raise SavedNodeError(f"Version {number} has no such result")
        try:
            copy_files(files)
            session.commit()
        except BaseException as e:
            saved.remove_files([target for _, target in files])
            if isinstance(e, FileNotFoundError):
                raise SavedNodeError("What this version was made with is missing") from None
            raise
    return made


def canvas_of(flow_id: str, number: int) -> list[dict]:
    """The nodes of a version as they were drawn, with results that a canvas can use."""
    held = take(flow_id, number)
    with get_sync_session() as session:
        nodes = find(session, flow_id, number).nodes
    return [
        {
            **{k: n[k] for k in ("id", "node_name", "in_ports", "gui_meta")},
            "params": n["params"] | ({"saved_id": held[n["id"]]} if n["id"] in held else {}),
        }
        for n in nodes
    ]


def trained(user_id: str, flow_id: str) -> list[dict]:
    """All that a flow can use, newest first, and in which of its versions each of them is.

    One that is only left in a version has no ``id`` but a ``node``, for ``take``.
    """
    found = saved.trained(user_id)
    by = {}
    for item in found:
        item |= {"versions": [], "here": item["project_id"] == flow_id}
        by[item["saved_at"].isoformat()] = item
    with get_sync_session() as session:
        versions = session.query(InferenceVersion).filter_by(project_id=flow_id)
        for version in versions.order_by(InferenceVersion.number.desc()):
            for node in trained_nodes(version):
                item = by.get(node["saved_at"])
                if item is None:
                    format = formats.extension(node["file"])
                    item = by[node["saved_at"]] = {
                        "id": None,
                        "node": node["id"],
                        "name": name_of(node),
                        "node_name": _facts(session, node, format)["node_name"],
                        "port_type": _port_type(version.nodes, node["id"]),
                        "saved_at": datetime.fromisoformat(node["saved_at"]),
                        "versions": [],
                    }
                    found.append(item)
                item["here"] = True
                if version.number not in item["versions"]:
                    item["versions"].append(version.number)
    return sorted(found, key=lambda item: item["saved_at"], reverse=True)
