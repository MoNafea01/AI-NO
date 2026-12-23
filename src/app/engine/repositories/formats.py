"""The files that results are kept in for the user: one format for each kind of result.

- ``pth``: a neural network, as a plain description of its layers and its weights
- ``csv``: a table, with the names of its columns
- ``npz``: images, sparse and very wide data, or several datasets joined together
- ``joblib``: everything else, such as a scikit-learn model

What passes between the nodes of a workflow is not kept in these, see ``execution.py``.
Only ``joblib`` files can run code when they are opened.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Callable
from typing import Any

from app.core.lazy import lazy

from ..compute import need_torch
from ..exceptions import ConfigurationError, DataLoadError

joblib, np, pd = lazy("joblib"), lazy("numpy"), lazy("pandas")

FORMATS = ("pth", "csv", "npz", "joblib")
# What is in a file that nothing else is known about.  A joblib file can hold anything.
KINDS = {"pth": "fitted_model", "csv": "data", "npz": "data"}
_MOST_COLUMNS = 16_384  # of a sheet in Excel


def extension(path: str) -> str:
    """The format a path names; empty if it is none of ours."""
    found = os.path.splitext(path)[1].lower().lstrip(".")
    return found if found in FORMATS else ""


def _is_network(value: Any) -> bool:
    return type(value).__module__ == "app.engine.nets.network" and type(value).__name__ == "Network"


def _is_plain(value: Any) -> bool:
    """An array that a file can hold without pickling it."""
    return isinstance(value, np.ndarray) and value.dtype.kind in "biufcUSmM"


def format_of(value: Any) -> str:
    """The format that suits a result."""
    if _is_network(value):
        return "pth"
    if isinstance(value, pd.DataFrame | pd.Series):
        value = value.to_numpy()
    if hasattr(value, "tocsr"):
        return "npz"
    if isinstance(value, np.ndarray):
        table = value.ndim in (1, 2) and value.dtype.kind in "biufUSOM"
        if table and value.size and (value.ndim == 1 or value.shape[1] <= _MOST_COLUMNS):
            return "csv"
        return "npz" if _is_plain(value) else "joblib"
    if isinstance(value, tuple) and value and all(_is_plain(part) for part in value):
        return "npz"
    return "joblib"


# ── Writing ───────────────────────────────────────────────────────────


def column_names(names: list[str] | None, count: int, key: str) -> list[str]:
    """``names`` if they fit, or else numbered ones."""
    if names and len(names) == count:
        return names
    return [key] if count == 1 else [f"{key}_{i}" for i in range(1, count + 1)]


def _write_csv(value: Any, path: str, names: list[str] | None, key: str) -> None:
    if not isinstance(value, pd.DataFrame):
        value = pd.DataFrame(np.asarray(value))
        value.columns = column_names(names, value.shape[1], key)
    value.to_csv(path, index=False, encoding="utf-8-sig")  # so that Excel reads every language


def _write_npz(value: Any, path: str) -> None:
    with open(path, "wb") as file:
        if hasattr(value, "tocsr"):
            from scipy import sparse

            sparse.save_npz(file, value.tocsr())
        elif isinstance(value, tuple):
            np.savez(file, **{f"part_{i}": part for i, part in enumerate(value, start=1)})
        else:
            np.savez(file, data=value)


def _write_pth(value: Any, path: str) -> None:
    need_torch()
    import torch

    torch.save(value.state(), path)


def written(path: str, write: Callable[[str], Any]) -> None:
    """Write-then-rename, so a crash never leaves half a file."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    # A short name: ids make artifact paths long, and Windows limits them to 260 characters.
    part = os.path.join(os.path.dirname(path), f".{uuid.uuid4().hex[:12]}.tmp")
    try:
        write(part)
        os.replace(part, path)
    finally:
        if os.path.exists(part):
            os.remove(part)


def write_file(value: Any, path: str, names: list[str] | None = None, key: str = "column") -> None:
    """Write ``value`` in the format that ``path`` ends with."""
    kind = extension(path)
    if kind == "csv":
        written(path, lambda part: _write_csv(value, part, names, key))
    elif kind == "npz":
        written(path, lambda part: _write_npz(value, part))
    elif kind == "pth":
        written(path, lambda part: _write_pth(value, part))
    else:
        written(path, lambda part: joblib.dump(value, part))


# ── Reading ───────────────────────────────────────────────────────────


def _read_npz(path: str) -> Any:
    with np.load(path, allow_pickle=False) as file:
        if "data" in file.files and "indptr" not in file.files:
            return file["data"]
        if "part_1" in file.files:
            return tuple(file[f"part_{i}"] for i in range(1, len(file.files) + 1))
        if "indptr" not in file.files and len(file.files) == 1:  # made by another program
            return file[file.files[0]]
    from scipy import sparse

    return sparse.load_npz(path)


def _read_pth(path: str) -> Any:
    need_torch()
    import torch

    from ..nets.network import Network

    # Only plain values and tensors: anything else in the file is refused, not run.
    return Network.from_state(torch.load(path, map_location="cpu", weights_only=True))


def read_file(path: str) -> tuple[Any, list[str] | None]:
    """``(what is in the file, the names of its columns if it is a table)``."""
    kind, name = extension(path), os.path.basename(path)
    try:
        if kind == "csv":
            table = pd.read_csv(path, float_precision="round_trip")
            values = table.to_numpy()
            names = [str(c) for c in table.columns]
            return (values[:, 0] if len(names) == 1 else values), names
        if kind == "npz":
            return _read_npz(path), None
        if kind == "pth":
            return _read_pth(path), None
        if kind == "joblib":
            return joblib.load(path), None
    except ConfigurationError:
        raise
    except Exception as e:
        what = "a network saved by AI-NO" if kind == "pth" else f"a .{kind} file that can be read"
        raise DataLoadError(f"{name} is not {what}: {str(e).splitlines()[0][:200]}") from e
    allowed = ", ".join(f".{f}" for f in FORMATS)
    raise DataLoadError(f"{name} cannot be loaded. Choose one of these files: {allowed}")
