"""The list of what a project's Node Savers wrote, so the editor can offer it again.

Kept as ``saved.json`` in the project's artifact directory.  ``kind`` is ``data``
when the saver was given data, and ``model`` when it was given a whole node; ``port_type``
is the exact kind of the output it came from ("fitted_model", "preprocessor", …).
"""

import json
import os
import threading
from datetime import datetime, timezone

from ..configs.const_ import SAVING_DIR

_lock = threading.Lock()


def _index(project_id) -> str:
    return os.path.join(SAVING_DIR, str(project_id), "saved.json")


def _read(project_id) -> list[dict]:
    try:
        with open(_index(project_id), encoding="utf-8") as f:
            entries = json.load(f)
        return entries if isinstance(entries, list) else []
    except (OSError, ValueError):
        return []


def _write(project_id, entries: list[dict]) -> None:
    path = _index(project_id)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    temporary = f"{path}.{os.getpid()}.{threading.get_ident()}"
    with open(temporary, "w", encoding="utf-8") as f:
        json.dump(entries, f, ensure_ascii=False, indent=1)
    os.replace(temporary, path)


def record(
    project_id, *, path: str, kind: str, name: str, node_name: str, port_type: str | None = None
) -> None:
    """Add a saved file, or move it to the top if it was saved before."""
    entry = {
        "path": path,
        "kind": kind,
        "name": name,
        "node_name": node_name,
        "port_type": port_type,
        "saved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    with _lock:
        entries = [e for e in _read(project_id) if e.get("path") != path]
        _write(project_id, [entry, *entries][:500])


def listing(project_id, *, exists) -> list[dict]:
    """The saved files that are still there, newest first. ``exists(path)`` decides."""
    return [e for e in _read(project_id) if e.get("path") and exists(e["path"])]


def port_type(project_id, path: str) -> str | None:
    """The kind of the saved result; None for a file saved before kinds were recorded."""
    return next((e.get("port_type") for e in _read(project_id) if e.get("path") == path), None)


def forget(project_id, path: str) -> bool:
    with _lock:
        entries = _read(project_id)
        kept = [e for e in entries if e.get("path") != path]
        if len(kept) == len(entries):
            return False
        _write(project_id, kept)
        return True
