"""Publishing an inference flow: what must be right first, and the version that is kept.

A version has its own copies of what was trained, so nothing that happens to the flow, to what was
saved or to the training changes it.  Everything here is synchronous and can need PyTorch
(``services/torch_process.py``), so a version is written only after its results were opened.
"""

import os
import shutil
from dataclasses import dataclass, field

from sqlalchemy.exc import IntegrityError

from app.core import catalog
from app.core.ids import new_id
from app.db.sql.models.endpoint import Endpoint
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

from . import examples
from .answer import Answerer
from .versions import judged, opened, seen_by, version_dir


@dataclass
class Check:
    """What publishing a flow as it is now would say."""

    nodes: list[dict] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)  # why it cannot be published
    warnings: list[str] = field(default_factory=list)  # what is probably wrong
    files: dict[str, str] = field(default_factory=dict)  # Trained node -> where its result is
    tried: dict | None = None  # how it did with its examples, if it has any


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
            # When it was saved says more of a result than its id: going back to a version copies it.
            {k: v for k, v in n["params"].items() if k not in ("source", "saved_id")},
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
        node.saved = {"trained_on": row.trained_on}  # as in the nodes of a version
        return formats.read_file(file)[0]

    return load


def classes(flow_id: str) -> dict[str, str]:
    """The classes that the flow as it is now can answer with, and their names in the training data."""
    answerer = _open_canvas(flow_id)
    found = answerer.classes
    if found is None:
        raise ValidationError(
            ["This flow does not answer with classes, so there is nothing to name"]
        )
    _, source, _ = answerer.steps[-1]
    names = examples.trained_names(source)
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
        made.tried = _tried(flow_id, answerer, made.nodes)
        if worse := _worse(made.tried):
            made.warnings.append(worse)
    return made


# ── Its examples ──


def _in_use(flow_id: str) -> InferenceVersion | None:
    """The version that answers now, or else the latest."""
    with get_sync_session() as session:
        endpoint = session.query(Endpoint).filter_by(project_id=flow_id).first()
        if endpoint and endpoint.version_id:
            return session.get(InferenceVersion, endpoint.version_id)
        return _latest(session, flow_id)


_last_tried: dict[str, tuple] = {}  # flow -> (what was tried, how that went)


def _tried(flow_id: str, answerer: Answerer, nodes: list[dict]) -> dict | None:
    """How the canvas and the version in use do, with the same examples.

    Publishing asks again right after the user was shown it, so the last one is remembered.
    """
    mine = examples.of_flow(flow_id)
    if not mine:
        return None
    version = _in_use(flow_id)
    what = (_essence(nodes), version and version.id, [e.id for e in mine])
    known, tried = _last_tried.get(flow_id, (None, None))
    if known != what:
        tried = _try(answerer, nodes, version, mine)
        if "now" in tried:
            _last_tried.clear()
            _last_tried[flow_id] = (what, tried)
    return tried


def _try(
    answerer: Answerer, nodes: list[dict], version: InferenceVersion | None, mine: list
) -> dict:
    try:
        now = examples.judge(answerer, mine)
    except ConfigurationError:  # no PyTorch
        raise
    except EngineError as e:
        return {"problem": str(e)}
    tried = {
        "now": examples.score(now),
        "answers": {e.id: j for e, j in zip(mine, now, strict=True)},
    }
    seen = seen_by(nodes, mine)
    tried["seen"] = None if seen is None else len(seen)
    if version:
        tried["before"] = {"number": version.number}
        try:
            earlier = judged(version, mine)
        except ConfigurationError:
            raise
        except (EngineError, OSError) as e:
            tried["before"]["problem"] = str(e)
        else:
            then = seen_by(version.nodes, mine)
            tried["before"] |= examples.score(earlier)
            tried["before"]["seen"] = None if then is None else len(then)
            rest = []  # to neither of them an example that it was trained on is a test
            for example, own, other in zip(mine, now, earlier, strict=True):
                if example.id not in (seen or set()) | (then or set()):
                    rest.append((own, other))
                    own["before"] = other
            if len(rest) < len(mine):
                both = [examples.score(list(j)) for j in zip(*rest, strict=True)]
                tried["unseen"] = dict(zip(("now", "before"), both)) or None
    return tried


def _worse(tried: dict | None) -> str | None:
    if tried is None:
        return None
    if problem := tried.get("problem"):
        return f"The examples could not be tried. {problem}"
    before = tried.get("before") or {}
    # What one of them was trained on is left out, if there is any.
    fair = tried.get("unseen", {"now": tried["now"], "before": before})
    if not fair or not examples.is_worse(fair["now"], fair["before"]):
        return None
    now, then = examples.in_words(fair["now"]), examples.in_words(fair["before"])
    which = "the examples that neither was trained on" if "unseen" in tried else "your examples"
    return f"It does worse with {which} than version {before['number']}: {now}, not {then}"


def _open_canvas(flow_id: str) -> Answerer:
    return _open_nodes(flow_id, *_read(flow_id))


def _open_nodes(flow_id: str, nodes: list, held: dict[str, SavedNode]) -> Answerer:
    if problems := _drawn_wrong(nodes, flow_id):
        raise ValidationError(problems)
    return Answerer(nodes, _loader(held, {}))


def try_examples(flow_id: str) -> dict:
    """How the canvas does with the examples, without publishing."""
    if not examples.of_flow(flow_id):
        return {}
    try:
        nodes, held = _read(flow_id)
        answerer = _open_nodes(flow_id, nodes, held)
        return _tried(flow_id, answerer, _as_published(nodes, held)) or {}
    except ConfigurationError:
        raise
    except EngineError as e:
        return {"problem": str(e)}


def add_examples(flow_id: str, path: str, extension: str, answer: str) -> dict:
    return examples.add_file(flow_id, _open_canvas(flow_id), path, extension, answer)


def add_held_out_examples(flow_id: str) -> dict:
    return examples.add_held_out(flow_id, _open_canvas(flow_id))


def _open_in_use(flow_id: str) -> Answerer:
    version = _in_use(flow_id)
    if version is None:
        raise ValidationError(["Publish a version first"])
    return opened(version)


def add_tried_example(flow_id: str, sent: list | bytes, name: str, answer: str) -> dict:
    """What was sent to the endpoint: it is as the version in use takes it, not as the canvas."""
    return examples.add_one(flow_id, _open_in_use(flow_id), sent, name, answer)


def right_answers(flow_id: str) -> list[str] | None:
    return examples.answers_of(_open_in_use(flow_id))


def _answers(tried: dict | None) -> dict | None:
    """Of the canvas alone, as a version keeps them."""
    if not (tried or {}).get("answers"):
        return None
    answers = tried["answers"].items()
    return {"answers": {e: {k: v for k, v in j.items() if k != "before"} for e, j in answers}}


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
        "tried": found.tried,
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
            tried=_answers(found.tried),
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
