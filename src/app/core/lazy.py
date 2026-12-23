"""Libraries that take seconds to load, and that the API needs only for some requests."""

import importlib
from typing import Any


class lazy:  # noqa: N801 — reads as an import: ``np = lazy("numpy")``
    """A module that is imported when something in it is first used.

    With ``from __future__ import annotations``, so that type hints do not count as a use.
    """

    def __init__(self, name: str):
        self._name = name

    def __getattr__(self, attribute: str) -> Any:
        return getattr(importlib.import_module(self._name), attribute)
