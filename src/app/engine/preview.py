"""Small JSON-safe summaries of node outputs.

Built by the worker when a result is saved, so the API can show results without
ever unpickling an artifact (slow, and unsafe by nature).
"""

from __future__ import annotations

import logging
import math
import re
from typing import Any

from app.core.lazy import lazy

from .progress import epochs_shown

np = lazy("numpy")

logger = logging.getLogger(__name__)

MAX_ROWS = 10
MAX_COLS = 20
MAX_TEXT = 100
MAX_ITEMS = 50

_PORT_KEY = re.compile(r"\d+:\d+")


def _cell(value: Any) -> Any:
    """Reduce one value to something JSON (and Postgres) can hold."""
    if isinstance(value, np.generic):
        value = value.item()
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value if abs(value) < 2**53 else str(value)
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    text = str(value).replace("\x00", "")
    return text if len(text) <= MAX_TEXT else text[:MAX_TEXT] + "…"


def _table(data: Any) -> dict:
    """Summarise a DataFrame, Series, sparse matrix or array of any rank."""
    out: dict[str, Any] = {"kind": "array", "shape": [int(n) for n in data.shape]}
    head = data[:MAX_ROWS]
    if hasattr(data, "columns"):
        out["columns"] = [_cell(c) for c in list(data.columns)[:MAX_COLS]]
    else:
        out["dtype"] = str(data.dtype)
    if hasattr(head, "toarray"):
        head = head.toarray()
    head = np.asarray(head)
    head = head.reshape(len(head), -1)[:, :MAX_COLS] if head.size else head.reshape(0, 0)
    out["rows"] = [[_cell(v) for v in row] for row in head]
    return out


def _describe(data: Any) -> dict:
    if data is None:
        return {"kind": "none"}
    if isinstance(data, np.ndarray) and data.ndim == 0:
        data = data.item()
    if isinstance(data, str | int | float | bool | np.generic):
        return {"kind": "scalar", "value": _cell(data)}
    if hasattr(data, "shape") and hasattr(data, "dtype") or hasattr(data, "columns"):
        return _table(data)

    name = type(data).__name__
    if hasattr(data, "layers") and hasattr(data, "count_params"):
        layers = [{"name": x.name, "class": x.kind} for x in data.layers[:MAX_ITEMS]]
        out = {"kind": "network", "class": name, "layers": layers}
        out["parameters"] = int(data.count_params())
        if data.training:
            out["training"] = {**data.training, **epochs_shown(data.training["epochs"])}
        return out
    if hasattr(data, "get_params"):
        params = list(data.get_params(deep=False).items())[:MAX_ITEMS]
        return {"kind": "model", "class": name, "params": {str(k): _cell(v) for k, v in params}}
    if isinstance(data, list):
        return _table(np.asarray(data, dtype=object))
    return {"kind": "object", "class": getattr(data, "kind", name)}


def _describe_safely(data: Any) -> dict:
    try:
        return _describe(data)
    except Exception:
        logger.warning("No preview for %s", type(data).__name__, exc_info=True)
        return {"kind": "object", "class": type(data).__name__}


def build_preview(data: Any) -> list[dict]:
    """Describe a node's result, one entry per output port.

    Never raises: a node must not fail because its result is hard to display.
    """
    if data is None:
        return []
    if isinstance(data, dict) and data and all(_PORT_KEY.fullmatch(str(k)) for k in data):
        return [{"port": str(k), **_describe_safely(v)} for k, v in data.items()]
    if isinstance(data, tuple):
        return [
            {"port": "0:0", "item": i, **_describe_safely(v)}
            for i, v in enumerate(data[:MAX_ITEMS])
        ]
    return [{"port": "0:0", **_describe_safely(data)}]
