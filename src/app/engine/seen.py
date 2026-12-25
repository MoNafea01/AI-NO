"""What a model was trained on, by fingerprints, so that an example it has seen can be told.

A fingerprint is the start of the SHA-256 of an image file, or of the values of a table's row.  Eight
bytes are enough: among a million of them, two are the same once in 37 million times.

- Next to the images of a Data Loader is a file with one for each, in their order.
- ``ARTIFACT_DIR/_seen/<hash>.npy`` has those that went into a training.  ``trained_on["seen"]`` of a saved
  result, and of a version, names it, so all that was trained on the same data shares one file.
"""

import hashlib
import json
import logging
import os
import time
from typing import Any

import numpy as np
from sqlalchemy import Text, cast

from app.core import catalog
from app.core.storage import resolve_dataset_path
from app.db.sql.models.inference_version import InferenceVersion
from app.db.sql.models.saved_node import SavedNode

from .configs.const_ import SAVING_DIR
from .images import is_image_set, load_images, mark
from .repositories import formats
from .repositories.db import get_sync_session
from .repositories.execution import EnginePersistence

logger = logging.getLogger(__name__)

_NEW = 3600  # seconds in which what names a file may still have to be written


# ── Rows of a table ──


def _number(value: Any) -> float | None:
    """As a file may have it: 5, 5.0 and "5" are the same."""
    if value is None:
        return float("nan")
    try:
        return float(value)
    except (TypeError, ValueError, OverflowError):
        return None


def _of_numbers(rows: np.ndarray) -> list[int]:
    rows = rows.astype("<f8", order="C") + 0.0  # not -0.0
    rows[np.isnan(rows)] = np.nan  # one of its many forms
    return [mark(row.data) for row in rows]


def of_row(values) -> int:
    numbers = [_number(v) for v in values]
    if None not in numbers:
        return _of_numbers(np.array([numbers]))[0]
    known = [
        str(v) if n is None else None if n != n else n for v, n in zip(values, numbers, strict=True)
    ]
    return mark(json.dumps(known).encode())


def of_table(table: Any) -> np.ndarray | None:
    table = np.asarray(table)
    if table.ndim == 1:
        table = table.reshape(-1, 1)
    if table.ndim != 2:
        return None
    of_numbers = table.dtype.kind in "biuf"
    return np.array(_of_numbers(table) if of_numbers else [*map(of_row, table)], np.uint64)


# ── Images ──


def _beside(result: str) -> str:
    """Where the fingerprints of the images in this result of a Data Loader are."""
    return os.path.splitext(result)[0] + ".npy"


def _write(path: str, marks: np.ndarray) -> None:
    def write(part: str) -> None:
        with open(part, "wb") as file:
            np.save(file, marks)

    formats.written(path, write)


def keep_beside(result: str, marks: np.ndarray | None) -> None:
    if marks is None:
        remove_beside(result)
    else:
        _write(_beside(result), marks)


def remove_beside(result: str) -> None:
    if os.path.splitext(result)[1] == ".pkl" and os.path.exists(_beside(result)):
        os.remove(_beside(result))


def _read_again(node, project_id: str) -> np.ndarray | None:
    """Of images that were loaded before AI-NO kept this, if their files are still the same."""
    from .recompute import file_fingerprint

    params, payload = node.params or {}, node.payload or {}
    if not params.get("dataset_path"):
        return None
    path = resolve_dataset_path(str(params["dataset_path"]), project_id)
    then = (payload.get("exec_inputs") or {}).get("fingerprint")
    if not is_image_set(path) or not then or then != file_fingerprint(project_id, params):
        return None
    some, seed = int(params.get("images_per_class") or 0), params.get("random_state", 42)
    if some and seed is None:  # others each time
        return None
    return load_images(path, 8, some, seed=seed).marks


def of_images(node, project_id: str) -> np.ndarray | None:
    """Of each image that a Data Loader gave, in order; None if it is not known, or gave no images."""
    result = (node.payload or {}).get("node_data")
    if node.node_name != catalog.DATA_LOADER or not result:
        return None
    if os.path.exists(_beside(result)):
        return np.load(_beside(result))
    if (marks := _read_again(node, project_id)) is not None:
        keep_beside(result, marks)
    return marks


def of_rows(node, ref: str, project_id: str) -> np.ndarray | None:
    """Of each row of this output, which data starts from; None if that cannot be told."""
    if (marks := of_images(node, project_id)) is not None:
        return marks
    return of_table(EnginePersistence.load_output(ref, project_id))


# ── What went into a training ──


def _file(name: str) -> str:
    return os.path.join(SAVING_DIR, "_seen", f"{name}.npy")


def keep(marks: np.ndarray) -> str:
    """Write them down, unless they are; returns the name to find them by."""
    marks = np.unique(marks)
    name = hashlib.sha256(marks.tobytes()).hexdigest()
    if os.path.exists(_file(name)):
        os.utime(_file(name))  # needed again, so not one to remove
    else:
        _write(_file(name), marks)
        remove_unused()
    return name


def read(name: str | None) -> np.ndarray | None:
    if not name or not os.path.exists(_file(name)):
        return None
    return np.load(_file(name))


def among(mine: list[int], known: np.ndarray) -> np.ndarray:
    """Which of these fingerprints are in what ``read`` gave, which is in order."""
    wanted = np.array(mine, np.uint64)
    if not len(known):
        return np.zeros(len(wanted), bool)
    places = np.searchsorted(known, wanted).clip(max=len(known) - 1)
    return known[places] == wanted


def remove_unused() -> None:
    """Remove those that no saved result and no version names any more."""
    folder = os.path.dirname(_file(""))
    if not os.path.isdir(folder):
        return
    with get_sync_session() as session:
        for entry in list(os.scandir(folder)):
            name, ending = os.path.splitext(entry.name)
            try:
                if ending != ".npy" or time.time() - entry.stat().st_mtime < _NEW:
                    continue
                used = any(
                    session.query(row.id).filter(cast(column, Text).contains(name)).first()
                    for row, column in (
                        (SavedNode, SavedNode.trained_on),
                        (InferenceVersion, InferenceVersion.nodes),
                    )
                )
                if not used:
                    os.remove(entry.path)
            except OSError as e:
                logger.warning("Could not remove %s: %s", entry.path, e)
