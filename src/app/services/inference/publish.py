"""Publishing an inference flow: what must be right first, and the version that is kept.

A version has its own copies of what was trained, so nothing that happens to the flow, to what was
saved or to the training changes it.  Everything here is synchronous and can need PyTorch
(``services/torch_process.py``), so a version is written only after its results were opened.
"""

import os
import shutil
from dataclasses import dataclass, field
from types import SimpleNamespace

from sqlalchemy.exc import IntegrityError

from app.core import catalog
from app.core.ids import new_id
from app.core.storage import versions_dir
from app.db.sql.models.inference_version import InferenceVersion
from app.db.sql.models.node import Node
from app.db.sql.models.project import Project
from app.db.sql.models.saved_node import SavedNode
from app.engine.connections import missing_inputs, wrong_inputs
from app.engine.exceptions import ConfigurationError, EngineError, ValidationError
from app.engine.lineage import fingerprint, title
from app.engine.other.inference import takes_image
from app.engine.repositories import formats, saved
from app.engine.repositories.db import get_sync_session

from .answer import Answerer


@dataclass
class Check:
    """What publishing a flow as it is now would say."""

    nodes: list[dict] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)  # why it cannot be published
    warnings: list[str] = field(default_factory=list)  # what is probably wrong
    files: dict[str, str] = field(default_factory=dict)  # Trained node -> where its result is


class PublishError(Exception):
    """``what`` is "problems", "warnings", "unchanged" or "again" (published twice at once)."""

    def __init__(self, what: str, messages: list[str]):
        self.what, self.messages = what, messages
        super().__init__(what, messages)


def _read(flow_id: str) -> tuple[list, dict[str, SavedNode]]:
    """The nodes of a flow, and what its Trained nodes hold, by node."""
    with get_sync_session() as session:
        nodes = session.query(Node).filter_by(project_id=flow_id).order_by(Node.id).all()
    rows = {n.id: saved.find(flow_id, n.params) for n in nodes if n.node_name == catalog.TRAINED}
    return nodes, {node_id: row for node_id, row in rows.items() if row}


def _as_published(nodes: list, held: dict[str, SavedNode]) -> list[dict]:
    kept = []
    for n in nodes:
        node = {
            "id": n.id,
            "node_name": n.node_name,
            "params": n.params or {},
            "in_ports": {k: ref for k, ref in (n.in_ports or {}).items() if ref},
            "gui_meta": n.gui_meta or {},
        }
        if row := held.get(n.id):
            node["saved_at"] = row.saved_at.isoformat()  # a Saver can replace what it saved
            # For a copy of the version, see ``copies.py``.
            about = {"node_name": row.node_name, "params": row.params, "trained_on": row.trained_on}
            node["saved"] = about
        kept.append(node)
    return kept


def _essence(nodes: list[dict]) -> dict:
    """What makes a version different: not where its nodes are, or what they are called."""
    return {
        n["id"]: (
            n["node_name"],
            {k: v for k, v in n["params"].items() if k != "source"},
            n["in_ports"],
            n.get("saved_at"),
        )
        for n in nodes
    }


def _drawn_wrong(nodes: list, flow_id: str) -> list[str]:
    found = []
    for name in (catalog.REQUEST, catalog.RESPONSE):
        if all(n.node_name != name for n in nodes):
            found.append(f"Add a {catalog.title(name)}")
    by_id = {n.id: n for n in nodes}
    for node in nodes:
        if missing := missing_inputs(node.node_name, node.in_ports, node.params):
            found.append(f"{title(node)} has nothing connected to {', '.join(missing)}")
        elif wrong := wrong_inputs(node, by_id, flow_id):
            found.append(wrong)
    return found


def _probably_wrong(answerer: Answerer, held: dict[str, SavedNode]) -> list[str]:
    """Where the data is not prepared as it was for the training."""
    found = []
    before: list[tuple[str, str, str]] = []  # (kind of node, name, fingerprint) of earlier steps
    for node, source, trained in answerer.steps:
        name = title(source)
        known = held[source.id].trained_on or {"steps": [], "whole": False}
        wanted = [s["fingerprint"] for s in known["steps"]]
        extra = [(kind, called) for kind, called, mark in before if mark not in wanted]
        here = [mark for _, _, mark in before]
        missing = [s for s in known["steps"] if s["fingerprint"] not in here]
        for step in missing:
            text = f"{name} was trained on data from {step['name']}, but this flow "
            other = any(kind == step["node_name"] for kind, _ in extra)
            text += "uses another one" if other else "does not use it"
            found.append(text)
        if not known["whole"]:
            found.append(
                f"AI-NO does not know all that was done to the data {name} was trained on. "
                "Check that this flow does the same"
            )
        elif not missing and extra:
            names = ", ".join(called for _, called in extra)
            found.append(f"This flow uses {names} before {name}, which the training did not")
        elif not missing and here != wanted:
            found.append(f"The steps before {name} are not in the order of the training")
        before.append((node.node_name, name, fingerprint(trained)))
    return found


def _loader(held: dict[str, SavedNode], files: dict[str, str]):
    """Opens what a Trained node holds, and notes in ``files`` where that is."""

    def load(node):
        row = held.get(node.id)
        file = saved.file_of(row) if row else ""
        if not node.params or not node.params.get("saved_id"):
            raise ValidationError([f"Choose what {title(node)} holds"])
        if not os.path.isfile(file):
            raise ValidationError([f"What {title(node)} holds was deleted. Choose another one"])
        files[node.id] = file
        return formats.read_file(file)[0]

    return load


def classes(flow_id: str) -> dict[str, str]:
    """The classes that the flow as it is now can answer with, and their names in the training data."""
    nodes, held = _read(flow_id)
    if problems := _drawn_wrong(nodes, flow_id):
        raise ValidationError(problems)
    answerer = Answerer(nodes, _loader(held, {}))
    found = answerer.classes
    if found is None:
        raise ValidationError(
            ["This flow does not answer with classes, so there is nothing to name"]
        )
    _, source, _ = answerer.steps[-1]
    names = saved.class_names(held[source.id])
    return {str(c): names.get(str(c), "") for c in found}


def check(flow_id: str) -> Check:
    nodes, held = _read(flow_id)
    made = Check(nodes=_as_published(nodes, held))
    made.problems = _drawn_wrong(nodes, flow_id)
    if made.problems:
        return made

    try:
        answerer = Answerer(nodes, _loader(held, made.files))
        unused = [title(n) for n in nodes if n.id not in answerer.used]
        made.problems = [f"{name} is not used. Connect it, or delete it" for name in unused]
        sample = answerer.request.params.get("sample")
        if not isinstance(sample, list) or all(v is None for v in sample):
            what = (
                "Choose a sample image"
                if takes_image(answerer.columns)
                else "Fill in the sample row"
            )
            made.problems.append(f"{what} in the Request, to try the flow with it")
        else:
            answerer.answer([sample])
    except ConfigurationError:  # no PyTorch
        raise
    except EngineError as e:
        made.problems.append(str(e))
    if not made.problems:
        made.warnings = _probably_wrong(answerer, held)
    return made


def is_changed(nodes: list[dict], latest: InferenceVersion | None) -> bool:
    return latest is None or _essence(nodes) != _essence(latest.nodes)


def _latest(session, flow_id: str) -> InferenceVersion | None:
    versions = session.query(InferenceVersion).filter_by(project_id=flow_id)
    return versions.order_by(InferenceVersion.number.desc()).first()


def preview(flow_id: str) -> dict:
    """What ``publish`` would do and say. Changes nothing."""
    nodes, held = _read(flow_id)
    with get_sync_session() as session:
        latest = _latest(session, flow_id)
        deleted = session.get(Project, flow_id).deleted_version
    number = max(deleted, latest.number if latest else 0) + 1
    changed = is_changed(_as_published(nodes, held), latest)
    found = check(flow_id) if changed else Check()
    return {
        "next_version": number,
        "changed": changed,
        "problems": found.problems,
        "warnings": found.warnings,
    }


def publish(flow_id: str, note: str, anyway: bool) -> str:
    """Keep the flow as its next version; returns the id of that."""
    found = check(flow_id)
    if found.problems:
        raise PublishError("problems", found.problems)
    with get_sync_session() as session:
        latest = _latest(session, flow_id)
        if not is_changed(found.nodes, latest):
            message = f"Nothing has changed since version {latest.number}"
            raise PublishError("unchanged", [message])
        if found.warnings and not anyway:
            raise PublishError("warnings", found.warnings)
        deleted = session.get(Project, flow_id).deleted_version
        version = InferenceVersion(
            id=new_id(),
            project_id=flow_id,
            number=max(deleted, latest.number if latest else 0) + 1,
            note=note,
        )
        folder = version_dir(version)
        try:
            os.makedirs(folder)
            for node in found.nodes:
                if file := found.files.get(node["id"]):
                    node["file"] = f"{node['id']}.{formats.extension(file)}"
                    shutil.copyfile(file, os.path.join(folder, node["file"]))
            version.nodes = found.nodes
            session.add(version)
            session.commit()
        except IntegrityError:
            shutil.rmtree(folder, ignore_errors=True)
            raise PublishError("again", ["This flow was just published"]) from None
        except BaseException:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        return version.id


def version_dir(version: InferenceVersion) -> str:
    return os.path.join(versions_dir(version.project_id), version.id)


def opened(version: InferenceVersion) -> Answerer:
    """A published version, ready to answer."""

    def load(node):
        return formats.read_file(os.path.join(version_dir(version), node.file))[0]

    return Answerer([SimpleNamespace(**{"file": None, **n}) for n in version.nodes], load)
