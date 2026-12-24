"""The folders of this computer, for choosing where a Saver writes (local edition only).

The local edition runs on the user's own computer, for that user alone, so it may
show them their own folders.  The server edition has no such endpoint.
"""

import asyncio
import os
import string
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException

from app.core.auth import get_current_user

from ...schemas.response import FolderResponse

folders_router = APIRouter(prefix="/folders", tags=["folders"])


def _places() -> list[str]:
    """Where browsing can start: the home folder, and each drive on Windows."""
    places = [str(Path.home())]
    if os.name == "nt":
        places += [f"{d}:\\" for d in string.ascii_uppercase if os.path.isdir(f"{d}:\\")]
    else:
        places.append("/")
    return places


def _look(path: str, extensions: set[str]) -> FolderResponse:
    folder = Path(path or Path.home()).expanduser()
    if not folder.is_absolute() or not folder.is_dir():
        raise HTTPException(status_code=404, detail=f"Folder not found: {path}")
    folder = folder.resolve()
    folders, files = [], []
    try:
        for entry in os.scandir(folder):
            if entry.name.startswith((".", "$")):
                continue
            try:
                if entry.is_dir():
                    folders.append(entry.name)
                elif extensions and os.path.splitext(entry.name)[1].lower() in extensions:
                    files.append(entry.name)
            except OSError:
                continue  # a link to nowhere, or no permission
    except PermissionError:
        raise HTTPException(status_code=403, detail=f"No permission to open {folder}") from None
    parent = folder.parent
    return FolderResponse(
        path=str(folder),
        parent=None if parent == folder else str(parent),
        folders=sorted(folders, key=str.lower),
        files=sorted(files, key=str.lower),
        places=_places(),
    )


@folders_router.get("/outputs", response_model=list[dict[str, str]])
async def outputs(path: str, _user: dict = Depends(get_current_user)):
    """What is in a zip file of outputs that was downloaded before: ``[{key, name, type}]``."""
    from app.engine.exceptions import DataLoadError
    from app.engine.repositories import formats

    if path.startswith(("\\\\", "//")) or not os.path.isabs(path) or not os.path.isfile(path):
        raise HTTPException(status_code=404, detail=f"File not found: {path}")
    try:
        return await asyncio.to_thread(formats.outputs_in, path)
    except DataLoadError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@folders_router.get("/", response_model=FolderResponse)
async def browse(path: str = "", extensions: str = "", _user: dict = Depends(get_current_user)):
    """A folder's subfolders, and its files with one of ``extensions`` (comma separated)."""
    wanted = {f".{e.strip().lstrip('.').lower()}" for e in extensions.split(",") if e.strip()}
    return await asyncio.to_thread(_look, path, wanted)
