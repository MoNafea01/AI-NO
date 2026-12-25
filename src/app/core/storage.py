"""Where each project's files live on disk, and which dataset files it may read."""

import hashlib
import logging
import os
import shutil
from collections.abc import Callable, Iterable

from app.core.config import settings
from app.core.paths import is_within

logger = logging.getLogger(__name__)

# Told the id of each project that is gone.
on_removed: list[Callable[[str], None]] = []


def _uploads_root() -> str:
    return os.path.join(settings.FILE_STORAGE_PATH, "projects")


def uploads_dir(project_id: str) -> str:
    """Directory holding one project's uploaded datasets."""
    return os.path.join(_uploads_root(), str(project_id))


def versions_dir(project_id: str) -> str:
    """What the published versions of an inference flow use, in a folder for each."""
    from app.engine.configs.const_ import SAVING_DIR

    return os.path.join(SAVING_DIR, "_endpoints", str(project_id))


def examples_dir(project_id: str) -> str:
    """The images that an inference flow is tried with."""
    return os.path.join(versions_dir(project_id), "examples")


def sha256_of(path: str) -> str:
    with open(path, "rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def _dataset_allowed(path: str, project_id: str | None) -> bool:
    from app.engine.configs.const_ import SAVING_DIR

    if project_id is not None:
        own = (uploads_dir(project_id), os.path.join(SAVING_DIR, str(project_id)))
        if any(is_within(root, path) for root in own):
            return True
    # Datasets placed directly in the storage dir are shared by everyone; the
    # uploads beneath it (and the root, which contains them) are not.
    root = settings.FILE_STORAGE_PATH
    return (
        is_within(root, path)
        and not is_within(_uploads_root(), path)
        and os.path.realpath(path) != os.path.realpath(root)
    )


def resolve_dataset_path(path: str, project_id: str | None) -> str:
    """Turn a ``dataset_path`` param into a real path the project may read.

    Accepts the name of a file uploaded to the project, the name of a shared
    dataset, or a full path.  Raises ``PermissionError`` / ``FileNotFoundError``.
    """
    candidates = [path]
    if not os.path.isabs(path):
        candidates.insert(0, os.path.join(settings.FILE_STORAGE_PATH, path))
        if project_id is not None:
            candidates.insert(0, os.path.join(uploads_dir(project_id), path))

    allowed = [c for c in candidates if _dataset_allowed(c, project_id)]
    if not allowed:
        raise PermissionError("dataset path is outside the allowed directory")
    for candidate in allowed:
        if os.path.exists(candidate):
            return os.path.realpath(candidate)
    raise FileNotFoundError(f"dataset not found: {path}")


def remove_project_files(project_ids: Iterable[str]) -> None:
    """Delete the uploads and artifacts of projects that no longer exist."""
    from app.engine import seen
    from app.engine.configs.const_ import SAVING_DIR

    for project_id in project_ids:
        for tell in on_removed:
            tell(project_id)
        folders = (
            uploads_dir(project_id),
            os.path.join(SAVING_DIR, str(project_id)),
            versions_dir(project_id),
        )
        for folder in folders:
            if os.path.isdir(folder):
                shutil.rmtree(folder, ignore_errors=True)
                if os.path.exists(folder):
                    logger.warning("Could not fully remove %s", folder)
    seen.remove_unused()
