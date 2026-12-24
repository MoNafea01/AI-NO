"""Why a node that ran before had to be computed again, said in words.

A hash only says that something changed.  So the runner also keeps what went into it
(``payload.exec_inputs``), and compares it with what goes in now.
"""

import os
from typing import Any

from app.core.storage import resolve_dataset_path
from app.engine import dag
from app.engine.repositories import saved

_FILE_PARAMS = ("dataset_path", "node_path", "saved_id")


def file_fingerprint(project_id: str, params: dict) -> str:
    """Identify the current version of the files a node reads, so edits invalidate the cache."""
    paths = []
    if params.get("dataset_path"):
        try:
            paths.append(resolve_dataset_path(str(params["dataset_path"]), project_id))
        except (PermissionError, FileNotFoundError):
            pass  # the loader reports it
    if params.get("saved_id") or params.get("node_path"):
        paths.append(saved.file_for(project_id, params))

    versions = []
    for path in paths:
        if os.path.exists(path):
            stat = os.stat(path)
            versions.append(f"{stat.st_mtime_ns}:{stat.st_size}")
    return "|".join(versions)


def execution_inputs(node, in_ports: dict, parent_hashes: dict[str, str], fingerprint: str) -> dict:
    """Everything a node's result depends on, as ``compute_node_hash`` sees it."""
    parents = dag.extract_node_ids(in_ports)
    return {
        "engine": dag.ENGINE_VERSION,
        "params": node.params or {},
        "in_ports": in_ports,
        "parents": {p: parent_hashes[p] for p in parents if p in parent_hashes},
        "fingerprint": fingerprint,
    }


def _shown(value: Any) -> str:
    if value is None or value == "":
        return "empty"
    text = str(value)
    return text if len(text) <= 40 else text[:40] + "…"


def _differences(old: dict, new: dict, names: dict[str, str]) -> list[str]:
    found = []
    if old.get("engine") != new["engine"]:
        found.append("AI-NO was updated")
    before, now = old.get("params") or {}, new["params"]
    # Sorted, as a database may hand the keys back in another order.
    changed = sorted(k for k in {**before, **now} if before.get(k) != now.get(k))
    if "outputs" in changed:  # a list, which a loader gets along with what it loads
        changed.remove("outputs")
        found += [] if changed else ["it gives other outputs"]
    found += [f"{k} changed from {_shown(before.get(k))} to {_shown(now.get(k))}" for k in changed]
    if (old.get("in_ports") or {}) != new["in_ports"]:
        found.append("its connections changed")
    parents = old.get("parents") or {}
    found += sorted(
        f"{names.get(p, 'a node before it')} changed"
        for p, value in new["parents"].items()
        if p in parents and parents[p] != value
    )
    if old.get("fingerprint") != new["fingerprint"] and not set(changed) & set(_FILE_PARAMS):
        path = next((str(now[k]) for k in _FILE_PARAMS[:2] if now.get(k)), "")
        found.append(f"{os.path.basename(path) or 'the file it reads'} has a new version")
    return found


def recompute_reason(
    payload: dict, inputs: dict, names: dict[str, str], *, always: bool = False
) -> str | None:
    """Why this node's earlier result was not kept; None if it had none, or nothing is known.

    ``names`` holds what to call the nodes before it, and ``always`` is for a node that is
    never cached.
    """
    artifact, old = payload.get("node_data"), payload.get("exec_inputs")
    if not artifact:
        return None
    if always:
        reasons = ["it saves a file every time it runs"]
    elif not os.path.exists(artifact):
        reasons = ["its result file was missing"]
    elif old is None:  # stopped right after its result was written
        return None
    else:
        reasons = _differences(old, inputs, names)
        if not reasons and not payload.get("exec_hash"):
            reasons = ["its last run did not finish"]
        reasons = reasons or ["its earlier result was no longer in the cache"]
    text = "; ".join(reasons)
    # A sentence, unless it starts with the name of a parameter or a node.
    return (
        text[0].upper() + text[1:] if text.startswith(("its ", "it ", "the ", "a node")) else text
    )
