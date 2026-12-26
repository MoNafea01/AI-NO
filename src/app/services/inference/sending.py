"""A draft of an inference flow, packed into one file for the server.

The server must not trust what a computer sends, and opening a joblib file runs the code in it. So models and
preprocessors go as skops files, which only hold what they learned, and networks as the plain
tensors they are saved as. ``server/opening.py`` opens them.

The zip file has ``flow.json``, and for each result ``<n>.skops`` or ``<n>.pth``, with ``<n>.npy`` for
the fingerprints of the rows it learned from.
"""

import copy
import json
import os
import tempfile
import zipfile
from importlib.metadata import version

import numpy as np

from app.engine import seen
from app.engine.configs.defaults import MODELS, PREPROCESSORS
from app.engine.exceptions import EngineError, ValidationError
from app.engine.lineage import trained_on
from app.engine.repositories import formats

from . import draft
from .answer import Answerer

FLOW = "flow.json"
_KNOWN = tuple(known["node"] for known in (*MODELS.values(), *PREPROCESSORS.values()))
# What these learned are rows of the training data themselves.
_KEEPS_ROWS = ("KNeighborsClassifier", "KNeighborsRegressor", "KNNImputer", "SVC", "SVR")


def _is_network(trained) -> bool:
    return formats.format_of(trained) == "pth"


def _check(trained, name: str) -> None:
    if type(trained) not in _KNOWN and not _is_network(trained):
        raise ValidationError(
            [f"{name} cannot be sent to the server. Only what AI-NO itself trains can"]
        )


def preview(project_id: str, workflow_id: str, node_id: str) -> dict:
    """As ``draft.preview``, with ``refs`` to ask the server for the flows made before."""
    trace = draft.traced(project_id, workflow_id, node_id)
    found = draft.shown(trace, draft.request_of(project_id, trace.data))
    keeps_rows = []
    for ref, (_, trained) in draft.opened(project_id, trace.trained).items():
        name = trace.trained[ref]
        _check(trained, name)
        if type(trained).__name__ in _KEEPS_ROWS:
            keeps_rows.append(name)
    return {**found, "keeps_rows": keeps_rows, "refs": trace.trained}


def answer_of(trace: draft.Trace, request: dict, results: dict) -> list | None:
    """What the draft answers to its sample; None if it cannot be tried as it is."""
    nodes = draft.drawn(trace, request, {ref: ref for ref in trace.trained}, {}, "", "")
    try:
        answerer = Answerer(nodes, lambda node: results[node.params["saved_id"]])
        return answerer.respond([request["sample"]]) if request.get("sample") else None
    except EngineError:
        return None


def _write(trained, path: str) -> None:
    if _is_network(trained):
        formats.write_file(trained, path)
        return
    import skops.io

    if hasattr(trained, "_fit_X") and hasattr(trained, "_tree"):
        # An index of the data that is next to it: it cannot be checked, so the server makes its own.
        trained = copy.copy(trained)
        trained._tree = None
    skops.io.dump(trained, path)


def pack(
    project_id: str,
    workflow_id: str,
    node_id: str,
    name: str = "",
    description: str = "",
    flow_id: str | None = None,
) -> str:
    """Write the file, and return where it is. With ``flow_id`` it is to update that flow."""
    trace = draft.traced(project_id, workflow_id, node_id)
    request = draft.request_of(project_id, trace.data)
    results = draft.opened(project_id, trace.trained)
    for ref, (_, trained) in results.items():
        _check(trained, trace.trained[ref])

    handle, target = tempfile.mkstemp(prefix="aino-", suffix=".zip")
    os.close(handle)
    try:
        with (
            tempfile.TemporaryDirectory(prefix="aino-") as folder,
            zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as together,
        ):
            listed = []
            for n, (ref, (node, trained)) in enumerate(results.items()):
                file = f"{n}.{'pth' if _is_network(trained) else 'skops'}"
                path = os.path.join(folder, file)
                _write(trained, path)
                together.write(path, file)
                known = trained_on(ref, project_id)
                marks = seen.read((known or {}).pop("seen", None))
                if marks is not None:
                    np.save(os.path.join(folder, f"{n}.npy"), marks)
                    together.write(os.path.join(folder, f"{n}.npy"), f"{n}.npy")
                listed.append(
                    {
                        "ref": ref,
                        "name": trace.trained[ref],
                        "kind": trace.kinds[ref],
                        "node_name": node["node_name"],
                        "params": node["params"] or {},
                        "trained_on": known,
                        "file": file,
                        "seen": marks is not None,
                    }
                )
            steps = [
                {
                    "node_name": s.node_name,
                    "title": s.title,
                    "params": s.params,
                    "trained": s.trained,
                }
                for s in trace.steps
            ]
            flow = {
                "name": name,
                "description": description,
                "flow_id": flow_id,
                "request": request,
                "has_data": bool(trace.data),
                "steps": steps,
                "trained": listed,
                "answer": answer_of(trace, request, {r: v for r, (_, v) in results.items()}),
                "made_with": version("scikit-learn"),
            }
            together.writestr(FLOW, json.dumps(flow, default=_as_json))
    except BaseException:
        os.remove(target)
        raise
    return target


def _as_json(value):
    """NumPy numbers, which params can have."""
    if isinstance(value, np.generic):
        return value.item()
    raise TypeError(f"{type(value).__name__} is not JSON")
