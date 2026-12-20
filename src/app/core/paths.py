"""Filesystem path containment.

User-supplied path fragments (dataset names, template names, export filenames)
must never determine *where* on disk the server reads or writes — only *which
file* inside a directory the server chose.  ``safe_join`` enforces that.
"""

import os

from fastapi import HTTPException, status


def _reject(detail: str) -> None:
    raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=detail)


def is_within(base: str, path: str) -> bool:
    """True if ``path`` resolves to ``base`` itself or to something beneath it."""
    base_real, real = os.path.realpath(base), os.path.realpath(path)
    return real == base_real or real.startswith(base_real + os.sep)


def safe_join(base: str, *parts: str) -> str:
    """Join ``parts`` beneath ``base`` and guarantee the result stays inside it.

    Absolute fragments and ``..`` segments are rejected outright; a symlink that
    would resolve outside ``base`` is rejected after normalisation.  ``base``
    itself need not exist yet.
    """
    for part in parts:
        if not part:
            continue
        if os.path.isabs(part) or part.startswith(("/", "\\")):
            _reject("absolute paths are not allowed")
        if ".." in part.replace("\\", "/").split("/"):
            _reject("path traversal is not allowed")

    base_real = os.path.realpath(base)
    candidate = os.path.realpath(os.path.join(base_real, *[p for p in parts if p]))
    if not is_within(base_real, candidate):
        _reject("resolved path escapes the allowed directory")
    return candidate
