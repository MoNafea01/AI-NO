"""Saved results: results kept to be used again, by Savers and by the user.

The database says what they are and where they can be seen (``SavedNode``).  A result is in
``ARTIFACT_DIR/_saved/<id>.<format>``, unless the user of the local edition saved it in a
folder of their own.  It is only ever opened for its owner.
"""

import logging
import os
import shutil
import threading
import uuid
from collections.abc import Iterator
from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException

from app.core import catalog
from app.core.config import settings
from app.core.ids import new_id, parse_id
from app.core.paths import safe_join
from app.db.sql.models.node import Node
from app.db.sql.models.project import Project
from app.db.sql.models.saved_node import SavedNode
from app.db.sql.models.workflow import Workflow
from app.engine.configs.const_ import SAVING_DIR
from app.engine.exceptions import DataLoadError, SavedNodeError, ValidationError

from . import formats
from .db import get_sync_session
from .execution import EnginePersistence

logger = logging.getLogger(__name__)

LEVELS = ("workflow", "project", "user")
# Two savers with one name must not both add a new entry.
_lock = threading.Lock()


# ── Files ─────────────────────────────────────────────────────────────


def _own_file(row: SavedNode) -> str:
    # A CSV file does not say whether 1 is a number or text, so a table becomes one only when it
    # leaves: in ``download``, or in a folder of the user's.
    ending = "joblib" if row.format == "csv" else row.format
    return os.path.join(SAVING_DIR, "_saved", f"{row.id}.{ending}")


def is_outside(path: str | None) -> bool:
    """Whether the result is in a folder of the user's own, which we never delete from."""
    return bool(path) and (os.path.isabs(path) or path.startswith(("\\\\", "//")))


def _project_file(project_id, path: str) -> str | None:
    try:
        return safe_join(os.path.join(SAVING_DIR, str(project_id)), path)
    except HTTPException:  # it points out of the project
        return None


def file_of(row: SavedNode) -> str:
    """Where the result is. It may not exist."""
    if is_outside(row.path):
        # A network address in an imported project could be anyone's: opening it runs its code.
        ours = settings.is_local and not row.path.startswith(("\\\\", "//"))
        return row.path if ours else ""
    return _own_file(row)


def remove_files(files: list[str]) -> None:
    for file in files:
        try:
            os.remove(file)
        except FileNotFoundError:
            pass
        except OSError as e:
            logger.warning("Could not remove %s: %s", file, e)


# ── Finding ───────────────────────────────────────────────────────────


def _owner(session, project_id: str) -> str:
    owner = session.query(Project.user_id).filter_by(id=project_id).scalar()
    if owner is None:
        raise ValidationError(["Project not found"])
    return owner


def find(project_id: str, params: dict | None) -> SavedNode | None:
    """The saved result that a loader of this project reads, if its owner has it.

    Its level is not checked: that decides where it is offered, and a copied workflow or a
    restored version must keep working.
    """
    params = params or {}
    wanted, path = params.get("saved_id"), str(params.get("node_path") or "")
    saved_id = parse_id(wanted)
    if not saved_id and (wanted or not is_outside(path)):
        return None
    with get_sync_session() as session:
        rows = session.query(SavedNode).filter_by(user_id=_owner(session, project_id))
        if saved_id:
            return rows.filter_by(id=saved_id).first()
        # A file the user picked can be one that a Saver wrote.
        return rows.filter_by(path=path).order_by(SavedNode.saved_at.desc()).first()


def port_type(project_id: str, params: dict | None, key: str) -> str | None:
    """The kind of what a loader gives as this output; None if nothing tells."""
    if row := find(project_id, params):
        return next((p["type"] for p in row.outputs or [] if p["key"] == key), row.port_type)
    return formats.KINDS.get(formats.extension(str((params or {}).get("node_path") or "")))


def file_for(project_id: str, params: dict | None) -> str:
    """The file a loader reads; empty if it names none that may be read."""
    params = params or {}
    path = str(params.get("node_path") or "")
    if row := find(project_id, params):
        return file_of(row)
    if params.get("saved_id") or not path or path.startswith(("\\\\", "//")):
        return ""
    if is_outside(path):
        return path if settings.is_local else ""
    # A zip file there is a dataset, which anyone could have made: opening results runs their code.
    return "" if formats.is_zip(path) else _project_file(project_id, path) or ""


# ── Saving ────────────────────────────────────────────────────────────


def load_source(port_ref: str, project_id: str) -> tuple[dict, Any]:
    """Return ``(node metadata, result)`` for ``"node_id[:key]"``.

    With a port, only that output of a multi-output node is returned.
    """
    node_id, _, port = str(port_ref).partition(":")
    if not parse_id(node_id):
        raise ValidationError([f"Invalid node reference: {port_ref}"])
    success, node = EnginePersistence.load_node_data(node_id=node_id, project_id=project_id)
    if not success:
        raise DataLoadError(str(node))
    data = node.pop("node_data")
    if data is None:
        raise DataLoadError("This node has no result yet. Run it first.")
    if port:
        data = EnginePersistence.load_output(port_ref, project_id)
    return node, data


def _parts(project_id: str, node_id: str, ports: list[str]) -> Iterator[dict]:
    """Outputs of a node, as ``formats.write_outputs`` takes them, one at a time."""
    from ..columns import columns_of
    from ..connections import output_kind

    for port in ports:
        ref = f"{node_id}:{port}"
        node, value = load_source(ref, project_id)
        about = (node["node_name"], node["params"])
        found = catalog.output_port(about[0], port, about[1]) or {}
        yield {
            "key": port,
            "name": found.get("name") or port,
            "type": output_kind(project_id, *about, port) or "node",
            "value": value,
            "columns": columns_of(ref, project_id),
        }


def _place(level: str, project_id: str | None, workflow_id: str | None) -> dict:
    if level not in LEVELS:
        raise ValidationError([f"Choose one of these levels: {', '.join(LEVELS)}"])
    if (level != "user" and not project_id) or (level == "workflow" and not workflow_id):
        raise ValidationError([f"Choose a {level} to keep it in"])
    return {
        "project_id": None if level == "user" else project_id,
        "workflow_id": workflow_id if level == "workflow" else None,
    }


def save(
    project_id: str,
    port_ref: str,
    name: str,
    *,
    level: str = "workflow",
    workflow_id: str | None = None,
    description: str = "",
    path: str | None = None,
    saver_id: str | None = None,
    source: tuple[dict, Any] | None = None,
    replace: bool = False,
    ports: list[str] | None = None,
    keep_in: str | None = None,
    port_type: str | None = None,
) -> str:
    """Keep a node's result; returns the saved result's id.

    With several ``ports``, those outputs are kept together, and a loader gives them all again.

    A saver that runs again replaces what it saved itself, and adds a new entry otherwise.
    By hand (without ``saver_id``) a name is used once at each level, see ``_taken``.
    Loaders that already ran keep their result until they run again.

    ``keep_in`` is another project to keep it in, and ``port_type`` what it is, if the caller knows.
    """
    from ..columns import columns_of
    from ..connections import output_kind
    from ..lineage import trained_on

    name = str(name or "").strip()
    if not name or len(name) > 255:
        raise ValidationError(["A name of 1 to 255 characters is required"])
    place = _place(level, keep_in or project_id, workflow_id)
    ports = list(dict.fromkeys(ports or []))
    if ports:
        port_ref = f"{str(port_ref).partition(':')[0]}:{ports[0]}"
    node, data = source or load_source(port_ref, project_id)
    port = str(port_ref).partition(":")[2]
    kind = output_kind(project_id, node["node_name"], node["params"], port) if port else None
    kind = port_type or kind
    columns = columns_of(port_ref, project_id)
    was_trained = len(ports) < 2 and kind in ("fitted_model", "fitted_preprocessor")
    lineage = trained_on(port_ref, project_id) if was_trained else None

    with _lock, get_sync_session() as session:
        named = session.query(SavedNode).filter_by(user_id=_owner(session, project_id), name=name)
        rows = named.filter_by(path=path)
        if saver_id:  # the ending is another one if something else is connected now
            stem = os.path.splitext(path)[0]
            paths = [f"{stem}.{f}" for f in formats.FORMATS]
            row = named.filter_by(saver_id=saver_id).filter(SavedNode.path.in_(paths)).first()
        else:
            row = _taken(session, _owner(session, project_id), name, place, replace)
        if row is None and is_outside(path):  # one file is one entry
            row = rows.first()
        if row is None:
            row = SavedNode(id=new_id(), user_id=_owner(session, project_id), name=name, **place)
            session.add(row)
        elif row.level != level:
            _put(row, place, _uses(session, row.user_id))
        before = [] if row.format is None or is_outside(row.path) else [_own_file(row)]
        several = len(ports) > 1
        row.format = "zip" if several else formats.format_of(data)
        row.columns, row.path, row.outputs = None if several else columns, path, None
        file = path if is_outside(path) else _own_file(row)
        if several:
            parts = _parts(project_id, node["node_id"], ports)
            row.outputs = formats.write_outputs(parts, file, exact=True)
            kind = "data" if all(p["type"] == "data" for p in row.outputs) else None
        else:
            formats.write_file(data, file, columns, port or "column")
            if kind == "any":  # from a loader of a file that does not say what is in it
                kind = formats.KINDS.get(row.format, "node")
        row.saver_id = saver_id
        row.description = str(description or "")
        row.node_name = node["node_name"]
        row.params = node["params"] or {}
        row.port_type = None if several else kind
        row.trained_on = lineage
        row.kind = "data" if kind == "data" else "model"
        row.saved_at = datetime.now(timezone.utc)
        session.commit()
        saved_id = row.id
    remove_files([old for old in before if old != file])
    return saved_id


def receive(flow_id: str, name: str, file: str, *, replace: bool = False, **about) -> str:
    """Keep a file that was made elsewhere, in a project; returns the saved result's id.

    ``about`` is the rest of the row: ``node_name``, ``params``, ``port_type`` and ``trained_on``.
    """
    place = _place("project", flow_id, None)
    with _lock, get_sync_session() as session:
        owner = _owner(session, flow_id)
        row = _taken(session, owner, name, place, replace)
        if row is None:
            row = SavedNode(id=new_id(), user_id=owner, name=name, **place)
            session.add(row)
        before = [_own_file(row)] if row.format else []
        row.format, row.kind, row.description = formats.extension(file), "model", ""
        row.columns = row.outputs = row.path = row.saver_id = None
        for key, value in about.items():
            setattr(row, key, value)
        row.saved_at = datetime.now(timezone.utc)
        target = _own_file(row)
        formats.written(target, lambda part: shutil.copyfile(file, part))
        session.commit()
        saved_id = row.id
    remove_files([old for old in before if old != target])
    return saved_id


def class_names(row: SavedNode | None) -> dict[str, str]:
    """What the classes of a saved model are called in the data it was trained on."""
    names = ((row.trained_on if row else None) or {}).get("classes") or []
    # The digits 0 to 9 are called just that.
    return {str(i): name for i, name in enumerate(names) if name != str(i)}


def only_used_in(user_id: str, saved_id: str | None, project_id: str) -> str | None:
    """The name of a result that is kept in this project and used nowhere else; otherwise None."""
    with get_sync_session() as session:
        row = session.query(SavedNode).filter_by(user_id=user_id, id=saved_id).first()
        if row is None or row.level != "project" or row.project_id != project_id:
            return None
        used = _used_in(row, _uses(session, user_id))
        return row.name if all(use["project_id"] == project_id for use in used) else None


def free_name(project_id: str, name: str) -> str:
    """This name, or one like it, that nothing kept for the whole project has."""
    with get_sync_session() as session:
        rows = session.query(SavedNode.name).filter_by(project_id=project_id, workflow_id=None)
        names = {taken for (taken,) in rows}
    found, n = name, 2
    while found in names:
        found, n = f"{name[:245]} {n}", n + 1
    return found


class NameTakenError(Exception):
    def __init__(self, message: str, by_saver: bool, suggestion: str):
        self.by_saver, self.suggestion = by_saver, suggestion
        super().__init__(message)

    def __reduce__(self):  # it can come from another process, see ``services/torch_process.py``
        return type(self), (str(self), self.by_saver, self.suggestion)


def _taken(session, user_id: str, name: str, place: dict, replace: bool) -> SavedNode | None:
    """What a result saved by hand replaces: the entry of this name at this level, if any.

    Only with ``replace``, and never one that a Saver would write over in the next run.
    """
    there = session.query(SavedNode).filter_by(user_id=user_id, **place)
    rows = there.order_by(SavedNode.saved_at.desc()).all()
    rows = [row for row in rows if os.path.isfile(file_of(row))]
    same = [row for row in rows if row.name == name]
    if not same:
        return None
    updated = _updated(session, user_id)
    by_saver = any(row.id in updated for row in same)
    if replace and not by_saver:
        return same[0]

    names, n = {row.name for row in rows}, 2
    while f"{name} {n}" in names:
        n += 1
    if by_saver:
        message = (
            f"A Saver already saves {name} here, and replaces it on every run. "
            "To keep this result as it is now, use another name"
        )
    else:
        message = f"{name} is already saved here. Replace it, or use another name"
        if used := _used_in(same[0], _uses(session, user_id)):
            message += f". It is used in {_places(used)}, which will load the new one"
    raise NameTakenError(message, by_saver, f"{name[:245]} {n}")


def _updated(session, user_id: str) -> set[str]:
    """The entries that a Saver replaces on every run: the last one each has saved.

    An earlier one, from before its name was changed, stays as it is.
    """
    rows = (
        session.query(SavedNode.saver_id, SavedNode.id)
        .join(Node, Node.id == SavedNode.saver_id)
        .filter(SavedNode.user_id == user_id)
        .order_by(SavedNode.saved_at)
    )
    return set(dict(rows.all()).values())


# ── Managing ──────────────────────────────────────────────────────────


# Nodes that name a saved result in their params.
_USERS = (catalog.RESULT_LOADER, catalog.TRAINED)


def _uses(session, user_id: str) -> list[tuple[dict, dict]]:
    """Every Loader and Trained node of the user: ``(its params, where it is)``."""
    loaders = (
        session.query(
            Node.params, Project.id, Project.name, Project.kind, Workflow.id, Workflow.name
        )
        .join(Project, Node.project_id == Project.id)
        .outerjoin(Workflow, Node.workflow_id == Workflow.id)
        .filter(Project.user_id == user_id, Node.node_name.in_(_USERS))
        .order_by(Project.name, Workflow.name)
    )
    keys = ("project_id", "project", "kind", "workflow_id", "workflow")
    return [(params or {}, dict(zip(keys, where))) for params, *where in loaders]


def _used_in(row: SavedNode, uses: list[tuple[dict, dict]]) -> list[dict]:
    found = []
    for params, where in uses:
        wanted = params.get("saved_id")
        by_path = is_outside(row.path) and params.get("node_path") == row.path
        if (wanted == row.id or (not wanted and by_path)) and where not in found:
            found.append(where)
    return found


def _view(row: SavedNode, uses: list[tuple[dict, dict]], updated: set[str]) -> dict:
    fields = "id level name description node_name kind port_type outputs format path saved_at"
    return {f: getattr(row, f) for f in fields.split()} | {
        "used_in": _used_in(row, uses),
        "updates": row.id in updated,
    }


def _places(used_in: list[dict]) -> str:
    return ", ".join(f"{u['project']} / {u['workflow'] or 'no workflow'}" for u in used_in)


def listing(user_id: str, project_id: str, workflow_id: str | None = None) -> list[dict]:
    """What can be seen from a workflow, newest first; without one, from all of the project's."""
    with get_sync_session() as session:
        query = session.query(SavedNode).filter(
            SavedNode.user_id == user_id,
            SavedNode.project_id.is_(None) | (SavedNode.project_id == project_id),
        )
        if workflow_id:
            query = query.filter(
                SavedNode.workflow_id.is_(None) | (SavedNode.workflow_id == workflow_id)
            )
        rows = query.order_by(SavedNode.saved_at.desc()).all()
        uses = _uses(session, user_id) if rows else []
        updated = _updated(session, user_id)
        return [_view(row, uses, updated) for row in rows if os.path.isfile(file_of(row))]


def trained(user_id: str) -> list[dict]:
    """What an inference flow can use, newest first: all that was trained, whatever its level."""
    fields = "id name node_name port_type path saved_at project_id"
    with get_sync_session() as session:
        rows = (
            session.query(SavedNode, Project.name)
            .outerjoin(Project, SavedNode.project_id == Project.id)
            .filter(
                SavedNode.user_id == user_id,
                SavedNode.port_type.in_(("fitted_model", "fitted_preprocessor")),
            )
            .order_by(SavedNode.saved_at.desc())
        ).all()
        uses = _uses(session, user_id) if rows else []
        return [
            {f: getattr(row, f) for f in fields.split()}
            | {"project": project, "used_in": _used_in(row, uses)}
            for row, project in rows
            if not row.outputs and os.path.isfile(file_of(row))
        ]


def _owned(session, user_id: str, saved_id: str) -> SavedNode:
    row = session.query(SavedNode).filter_by(id=saved_id, user_id=user_id).first()
    if row is None:
        raise SavedNodeError("Saved result not found")
    return row


def download(user_id: str, saved_id: str) -> tuple[str, str, bool]:
    """``(its file, what to call it, whether to remove the file afterwards)``."""
    with get_sync_session() as session:
        row = _owned(session, user_id, saved_id)
        if not os.path.isfile(file_of(row)):
            raise SavedNodeError("The saved file is missing")
        file, name = file_of(row), f"{row.name}.{row.format}"
        if formats.extension(file) == row.format:
            return file, name, False
        made = _made(row.format)
        if row.outputs:
            formats.write_outputs(formats.read_outputs(file), made)
            return made, name, True
        formats.write_file(formats.read_file(file)[0], made, row.columns)
        return made, name, True


def _made(ending: str) -> str:
    """Where to write a file that is only there to be downloaded."""
    return os.path.join(SAVING_DIR, "_saved", f".{uuid.uuid4().hex[:12]}.{ending}")


def _result_file(project_id: str, port_ref: str) -> str:
    from ..columns import columns_of

    _, data = load_source(port_ref, project_id)
    made = _made(formats.format_of(data))
    key = str(port_ref).partition(":")[2] or "column"
    formats.write_file(data, made, columns_of(port_ref, project_id), key)
    return made


def download_result(project_id: str, node_id: str, ports: list[str], name: str) -> tuple[str, str]:
    """A node's result as a file, without keeping it: ``(the file, what to call it)``.

    One output, or the whole result without ``ports``, is a file of its kind. Several are a
    zip file with one of those for each, called after the output, which a loader can open again.
    The caller removes the file.
    """
    ports = list(dict.fromkeys(ports))
    if len(ports) < 2:
        port = "".join(ports)
        made = _result_file(project_id, f"{node_id}:{port}" if port else node_id)
        return made, f"{name} {port}".strip() + f".{formats.extension(made)}"
    made = _made("zip")
    formats.write_outputs(_parts(project_id, node_id, ports), made)
    return made, f"{name}.zip"


class UsedElsewhereError(Exception):
    def __init__(self, used_in: list[dict]):
        self.used_in = used_in
        super().__init__(f"It is used in {_places(used_in)}, where it would no longer be seen")


def _put(row: SavedNode, place: dict, uses: list[tuple[dict, dict]]) -> None:
    """Change the level, unless a loader outside the new one uses it.

    An inference flow is offered what was trained at every level.
    """
    outside = [
        use
        for use in _used_in(row, uses)
        if use["kind"] != "inference"
        and any(value and use[key] != value for key, value in place.items())
    ]
    if outside:
        raise UsedElsewhereError(outside)
    row.project_id, row.workflow_id = place["project_id"], place["workflow_id"]


def move(
    user_id: str, saved_id: str, level: str, project_id: str | None, workflow_id: str | None
) -> dict:
    """Change the level, also in its Saver, which would otherwise change it back."""
    place = _place(level, project_id, workflow_id)
    with get_sync_session() as session:
        row = _owned(session, user_id, saved_id)
        uses = _uses(session, user_id)
        _put(row, place, uses)
        if saver := row.saver_id and session.get(Node, row.saver_id):
            saver.params = {**(saver.params or {}), "level": level}
        session.commit()
        return _view(row, uses, _updated(session, user_id))


def copy(
    user_id: str,
    saved_id: str,
    name: str,
    level: str,
    project_id: str | None,
    workflow_id: str | None,
) -> dict:
    """Another saved result with the same result, that no saver replaces."""
    name = str(name or "").strip()
    if not name or len(name) > 255:
        raise ValidationError(["A name of 1 to 255 characters is required"])
    place = _place(level, project_id, workflow_id)
    with get_sync_session() as session:
        row = _owned(session, user_id, saved_id)
        file = file_of(row)
        if not os.path.isfile(file):
            raise SavedNodeError("The saved file is missing")
        same = (
            "user_id",
            "description",
            "node_name",
            "params",
            "kind",
            "port_type",
            "outputs",
            "format",
            "columns",
            "trained_on",
        )
        made = SavedNode(id=new_id(), name=name, **place, **{f: getattr(row, f) for f in same})
        made.saved_at = datetime.now(timezone.utc)
        target = _own_file(made)
        if formats.extension(file) == formats.extension(target):
            formats.written(target, lambda part: shutil.copyfile(file, part))
        else:  # a table in a folder of the user's
            formats.write_file(formats.read_file(file)[0], target)
        session.add(made)
        session.commit()
        return _view(made, [], set())


def delete(user_id: str, saved_id: str) -> None:
    """Forget it. Its file goes too, except in a folder of the user's own."""
    with get_sync_session() as session:
        row = _owned(session, user_id, saved_id)
        files = [] if is_outside(row.path) else [file_of(row)]
        session.delete(row)
        session.commit()
    remove_files(files)


def release(
    user_id: str,
    *,
    project_ids: list[str] | None = None,
    workflow_id: str | None = None,
    keep: str | None = None,
) -> list[str]:
    """Before a workflow or projects are deleted: move what is saved there up to ``keep``.

    Otherwise the entries go with them, and the files to remove afterwards are returned.  What
    was saved in a subflow and is used elsewhere always moves: deleting a subflow breaks no workflow.
    So does what an inference flow uses: deleting where it was trained breaks no inference flow.
    """
    with get_sync_session() as session:
        query = session.query(SavedNode).filter(SavedNode.user_id == user_id)
        if workflow_id:
            rows = query.filter(SavedNode.workflow_id == workflow_id).all()
        else:
            rows = query.filter(SavedNode.project_id.in_(project_ids or [])).all()
        going = rows if keep is None else []
        if going:
            deleted = set(project_ids or [])
            uses = _uses(session, user_id)
            kinds = session.query(Project.id).filter(
                Project.id.in_(deleted), Project.kind == "subflow"
            )
            subflows = {subflow_id for (subflow_id,) in kinds}
            wanted = {
                row.id
                for row in rows
                if any(
                    use["project_id"] not in deleted
                    and (row.project_id in subflows or use["kind"] == "inference")
                    for use in _used_in(row, uses)
                )
            }
            going = [row for row in rows if row.id not in wanted]
            rows = [row for row in rows if row.id in wanted]
            keep = "user"
        files = [file_of(row) for row in going if not is_outside(row.path)]
        for row in rows if keep else ():
            row.workflow_id = None
            if keep == "user":
                row.project_id = None
        session.commit()
        return files
