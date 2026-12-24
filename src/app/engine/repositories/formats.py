"""The files that results are kept in for the user: one format for each kind of result.

- ``pth``: a neural network, as a plain description of its layers and its weights
- ``csv``: a table, with the names of its columns
- ``npz``: images, sparse and very wide data, or several datasets joined together
- ``json``: a number, such as a score, a text, or lists of them
- ``joblib``: everything else, such as a scikit-learn model
- ``zip``: several outputs of a node, each in a file of its kind, and a list of them

What passes between the nodes of a workflow is not kept in these, see ``execution.py``.
Only ``joblib`` files can run code when they are opened.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import uuid
import zipfile
from collections.abc import Callable, Iterable, Iterator
from typing import Any

from app.core import catalog
from app.core.lazy import lazy

from ..compute import need_torch
from ..exceptions import ConfigurationError, DataLoadError

joblib, np, pd = lazy("joblib"), lazy("numpy"), lazy("pandas")

FORMATS = ("pth", "csv", "npz", "json", "joblib")
# What is in a file that nothing else is known about.  A joblib file can hold anything.
KINDS = {"pth": "fitted_model", "csv": "data", "npz": "data"}
_LIST = "outputs.json"  # in a zip file: what its other files are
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


def _is_simple(value: Any) -> bool:
    """Whether a JSON file gives it back as it was."""
    if isinstance(value, list):
        return all(map(_is_simple, value))
    if isinstance(value, dict):
        return all(isinstance(k, str) and _is_simple(v) for k, v in value.items())
    return value is None or isinstance(value, str | bool | int | float)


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
    return "json" if _is_simple(value) else "joblib"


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


def _write_json(value: Any, path: str) -> None:
    with open(path, "w", encoding="utf-8") as file:
        json.dump(value, file, ensure_ascii=False, indent=1)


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
    elif kind == "json":
        written(path, lambda part: _write_json(value, part))
    elif kind == "pth":
        written(path, lambda part: _write_pth(value, part))
    else:
        written(path, lambda part: joblib.dump(value, part))


def write_outputs(parts: Iterable[dict], path: str, exact: bool = False) -> list[dict]:
    """Write several outputs as one zip file; returns what each is, ``[{key, name, type}]``.

    A part also has its ``value`` and ``columns``.  With ``exact`` a table keeps its types,
    which a CSV file does not.
    """
    listed = []

    def write(target: str) -> None:
        folder = tempfile.TemporaryDirectory(prefix=".", dir=os.path.dirname(path))
        together = zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=1)
        with folder as inside, together:
            for part in parts:
                ending = format_of(part["value"])
                ending = "joblib" if exact and ending == "csv" else ending
                file = os.path.join(inside, f"part.{ending}")
                write_file(part["value"], file, part["columns"], part["key"])
                name = f"{part['key']}.{ending}"
                together.write(file, name)
                os.remove(file)
                about = {k: part[k] for k in ("key", "name", "type", "columns")}
                listed.append({**about, "file": name})
            together.writestr(_LIST, json.dumps({"outputs": listed}, indent=1))

    written(path, write)
    return catalog.clean_outputs(listed)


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
        if kind == "json":
            with open(path, encoding="utf-8-sig") as file:
                return json.load(file), None
        if kind == "joblib":
            return joblib.load(path), None
    except ConfigurationError:
        raise
    except Exception as e:
        what = "a network saved by AI-NO" if kind == "pth" else f"a .{kind} file that can be read"
        raise DataLoadError(f"{name} is not {what}: {str(e).splitlines()[0][:200]}") from e
    allowed = ", ".join(f".{f}" for f in (*FORMATS, "zip"))
    raise DataLoadError(f"{name} cannot be loaded. Choose one of these files: {allowed}")


def is_zip(path: str) -> bool:
    return str(path).lower().endswith(".zip")


def _listed(together: zipfile.ZipFile, name: str) -> list[dict]:
    try:
        with together.open(_LIST) as file:
            found = json.loads(file.read(10_000_000))["outputs"]
        about = {p["key"]: p for p in reversed(found)}
        return [{**about[p["key"]], **p} for p in catalog.clean_outputs(found)]
    except (KeyError, TypeError, ValueError) as e:
        from ..images import has_classes  # it takes a while to import

        if has_classes(together.namelist()):
            raise DataLoadError(
                f"{name} is a dataset of images, not a saved result. Load it with a Data Loader"
            ) from e
        raise DataLoadError(
            f"{name} does not say which outputs are in it. Extract it, and choose one of its files"
        ) from e


def _opened(path: str) -> zipfile.ZipFile:
    try:
        return zipfile.ZipFile(path)
    except (OSError, zipfile.BadZipFile) as e:
        raise DataLoadError(f"{os.path.basename(path)} is not a zip file that can be read") from e


def outputs_in(path: str) -> list[dict]:
    """What is in a zip file of outputs, without opening them: ``[{key, name, type}]``."""
    with _opened(path) as together:
        return catalog.clean_outputs(_listed(together, os.path.basename(path)))


def read_outputs(path: str, only: tuple[str, ...] = ()) -> Iterator[dict]:
    """The outputs in a zip file: ``{key, name, type, value, columns}``, one at a time.

    ``only`` are the keys of the ones to read.
    """
    name = os.path.basename(path)
    with _opened(path) as together, tempfile.TemporaryDirectory() as folder:
        for part in _listed(together, name):
            if only and part["key"] not in only:
                continue
            # Never under the name it has in the file, which could lead out of the folder.
            file = os.path.join(folder, f"part.{extension(str(part.get('file'))) or 'unknown'}")
            try:
                with together.open(str(part.get("file"))) as packed, open(file, "wb") as out:
                    shutil.copyfileobj(packed, out)
                value, columns = read_file(file)
            except (KeyError, OSError, zipfile.BadZipFile, DataLoadError) as e:
                raise DataLoadError(f"{part['name']} in {name} cannot be read") from e
            os.remove(file)
            yield {**part, "value": value, "columns": part.get("columns") or columns}


def is_outputs(path: str) -> bool:
    """Whether it is a zip file made by :func:`write_outputs`."""
    if not is_zip(path) or not os.path.isfile(path):
        return False
    with _opened(path) as together:
        return _LIST in together.namelist()


def read_dataset(path: str) -> dict[str, dict]:
    """The outputs ``X`` and ``y`` in a zip file, if they are in it.

    Datasets can come from anyone, so a file that can run code is not opened.
    """
    name = os.path.basename(path)
    with _opened(path) as together:
        listed = {p["key"]: str(p.get("file")) for p in _listed(together, name)}
    if "X" not in listed:
        raise DataLoadError(
            f"{name} has no X, only {', '.join(listed) or 'an empty list'}. "
            "Use a Loader to get its outputs"
        )
    if any(extension(listed.get(key, "")) == "joblib" for key in ("X", "y")):
        raise DataLoadError(f"{name} is not only data. Use a Loader to get its outputs")
    return {part["key"]: part for part in read_outputs(path, ("X", "y"))}
