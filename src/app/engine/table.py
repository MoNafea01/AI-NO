"""The table in a file, to look at before anything runs. The Data Loader reads it the same way."""

from __future__ import annotations

import os
from functools import lru_cache
from typing import Any

import numpy as np
import pandas as pd

EXTENSIONS = (".csv", ".tsv", ".xlsx")
PAGE = 50
# Of a wider table, the first columns are shown, and the last one, which is the target.
MAX_COLUMNS = 100
_BARS = 12
_VALUES = 5
# Whole numbers with this few values are more likely classes than amounts.
_FEW = 10
_LONGEST = 200


def read_table(path: str, **options: Any) -> pd.DataFrame:
    extension = os.path.splitext(path)[1].lower()
    if extension == ".xlsx":
        return pd.read_excel(path, **options)
    return pd.read_csv(path, sep="\t" if extension == ".tsv" else ",", **options)


def _unreadable(error: Exception) -> ValueError:
    why = str(error).removeprefix("Error tokenizing data. C error: ").strip()
    return ValueError(f"The file cannot be read as a table: {why}")


def _open(path: str, **options: Any) -> pd.DataFrame:
    """A ``ValueError`` if there is no table in the file."""
    if os.path.splitext(path)[1].lower() not in EXTENSIONS:
        raise ValueError("Only a CSV, TSV or Excel file has a table")
    try:
        return read_table(path, **options)
    except OSError:
        raise
    except Exception as e:
        raise _unreadable(e) from e


def _shown(count: int) -> list[int]:
    return list(range(count)) if count <= MAX_COLUMNS else [*range(MAX_COLUMNS - 1), count - 1]


def _text(value: Any) -> str | None:
    if pd.isna(value):
        return None
    text = str(value)
    return text if len(text) <= _LONGEST else text[:_LONGEST] + "…"


def _column(name: str, values: pd.Series) -> dict:
    """What is in a column: ``bars`` of ranges for amounts, else its most frequent ``values``."""
    there = values.dropna()
    about: dict[str, Any] = {"name": name, "missing": int(len(values) - len(there))}
    number = pd.api.types.is_numeric_dtype(values) and not pd.api.types.is_bool_dtype(values)
    if number:
        there = there[np.isfinite(there.to_numpy(dtype=float))]
    else:
        there = there.astype(str)
    about |= {"kind": "number" if number else "text", "distinct": int(there.nunique())}
    if not len(there):
        return about
    if number:
        amounts = there.to_numpy(dtype=float)
        about |= {"min": float(amounts.min()), "max": float(amounts.max())}
        with np.errstate(over="ignore"):
            mean = float(amounts.mean())
        about["mean"] = mean if np.isfinite(mean) else None
        if about["distinct"] > _FEW or (amounts % 1).any():
            try:
                counts = np.histogram(amounts, bins=_BARS)[0]
            except ValueError:  # the numbers are too close together, or too far apart
                return about
            return about | {"bars": [int(n) for n in counts]}
    most = there.value_counts().head(_VALUES)
    whole = number and (there % 1 == 0).all()
    about["values"] = [
        {"value": _text(int(v) if whole else v), "count": int(n)} for v, n in most.items()
    ]
    return about


def summary_of(path: str) -> dict:
    """How many rows there are, and what is in each column."""
    table = _open(path)
    shown = _shown(table.shape[1])
    return {
        "rows": len(table),
        "column_count": table.shape[1],
        "missing": int(table.isna().sum().sum()),
        "columns": [_column(str(table.columns[i]), table.iloc[:, i]) for i in shown],
        "has_target": table.shape[1] > 1,
    }


@lru_cache(maxsize=1)
def _excel(path: str, changed: int, size: int) -> pd.DataFrame:
    """Kept for the next page: an Excel file has to be read whole, which is slow."""
    return _open(path, dtype=object)


def rows_of(path: str, start: int) -> list[list[str | None]]:
    """A page of the rows, as they are written in the file."""
    if path.lower().endswith(".xlsx"):
        info = os.stat(path)
        part = _excel(path, info.st_mtime_ns, info.st_size).iloc[start : start + PAGE]
    else:
        parts = []
        try:
            with _open(path, dtype=str, chunksize=10_000) as chunks:
                before = 0
                for chunk in chunks:
                    parts.append(chunk.iloc[max(0, start - before) : start + PAGE - before])
                    before += len(chunk)
                    if before >= start + PAGE:
                        break
        except pd.errors.ParserError as e:
            raise _unreadable(e) from e
        part = pd.concat(parts) if parts else pd.DataFrame()
    part = part.iloc[:, _shown(part.shape[1])]
    return [[_text(v) for v in row] for row in part.itertuples(index=False, name=None)]
