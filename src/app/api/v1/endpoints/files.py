"""Dataset files uploaded to a project.

A stored file's ``name`` is what a data loader's ``dataset_path`` param takes.
"""

import asyncio
import os
import uuid

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status

from app.core.config import settings
from app.core.ids import Id
from app.core.ownership import require_project
from app.core.storage import sha256_of, uploads_dir
from app.core.utils import get_clean_file_name

from ...schemas.response import FileResponse, MessageResponse

files_router = APIRouter(prefix="/files", tags=["files"])

# Never .pkl: opening one runs whatever code it contains.
ALLOWED_EXTENSIONS = {".csv", ".tsv", ".xlsx", ".zip"}


def _clean_name(filename: str | None) -> str:
    """Reduce a client-supplied name to a plain file name with a known extension."""
    base = (filename or "").replace("\\", "/").rsplit("/", 1)[-1]
    stem, extension = os.path.splitext(get_clean_file_name(base))
    stem = stem.strip(".")[:150]
    if not stem or extension.lower() not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file. Allowed types: {', '.join(sorted(ALLOWED_EXTENSIONS))}",
        )
    return stem + extension.lower()


def store_upload(source, folder: str, name: str, max_bytes: int) -> int:
    """Copy to a temporary file, then rename; nothing is replaced on failure."""
    os.makedirs(folder, exist_ok=True)
    tmp_path = os.path.join(folder, f".{uuid.uuid4().hex}.part")
    try:
        size = 0
        with open(tmp_path, "wb") as target:
            while chunk := source.read(settings.FILE_DEFAULT_CHUNK_SIZE):
                size += len(chunk)
                if size > max_bytes:
                    raise HTTPException(
                        status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                        detail=f"File is larger than {settings.FILE_MAX_SIZE_MB} MB",
                    )
                target.write(chunk)
        os.replace(tmp_path, os.path.join(folder, name))
        return size
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


@files_router.post(
    "/",
    response_model=FileResponse,
    response_model_exclude_none=True,
    status_code=status.HTTP_201_CREATED,
)
async def upload_file(
    project_id: Id,
    file: UploadFile = File(...),
    overwrite: bool = False,
    _project=Depends(require_project),
):
    """Upload a dataset (csv, tsv, xlsx, or a zip: class folders with images, or X and y)."""
    if not settings.can_upload:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Uploading is turned off on this server")
    name = _clean_name(file.filename)
    folder = uploads_dir(project_id)
    if not overwrite and os.path.exists(os.path.join(folder, name)):
        raise HTTPException(status_code=409, detail=f"'{name}' already exists")
    max_bytes = settings.FILE_MAX_SIZE_MB * 1024 * 1024
    size = await asyncio.to_thread(store_upload, file.file, folder, name, max_bytes)
    return FileResponse(name=name, size=size)


@files_router.get("/", response_model=list[FileResponse], response_model_exclude_none=True)
async def list_files(project_id: Id, digest: bool = False, _project=Depends(require_project)):
    """List the project's uploaded datasets. ``digest`` also tells what is in them."""
    folder = uploads_dir(project_id)
    if not os.path.isdir(folder):
        return []
    with os.scandir(folder) as entries:
        files = [
            FileResponse(name=e.name, size=e.stat().st_size)
            for e in entries
            if e.is_file() and not e.name.startswith(".")
        ]
    if digest:
        for file in files:
            file.sha256 = await asyncio.to_thread(sha256_of, os.path.join(folder, file.name))
    return sorted(files, key=lambda f: f.name)


@files_router.delete("/{name}", response_model=MessageResponse)
async def delete_file(name: str, project_id: Id, _project=Depends(require_project)):
    """Delete an uploaded dataset."""
    path = os.path.join(uploads_dir(project_id), _clean_name(name))
    if not os.path.isfile(path):
        raise HTTPException(status_code=404, detail="File not found")
    os.remove(path)
    return MessageResponse(message="File deleted")
