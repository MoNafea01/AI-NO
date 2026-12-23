"""Where networks are trained: on the processor (CPU) or on an NVIDIA GPU.

PyTorch is imported inside the functions, so the API can import this module.
"""

import functools
import logging
import multiprocessing
from concurrent.futures import ProcessPoolExecutor

logger = logging.getLogger(__name__)

DEVICES = ("auto", "cpu", "gpu")
_choice = "auto"


def use_device(choice: str | None) -> None:
    """What every network of this process trains and predicts on, from now on."""
    global _choice
    _choice = choice if choice in DEVICES else "auto"


def device_of(project_id: str) -> str | None:
    """What the project's owner chose in the settings."""
    from app.db.sql.models.project import Project
    from app.db.sql.models.user import User
    from app.engine.repositories.db import get_sync_session

    with get_sync_session() as session:
        found = (
            session.query(User.preferences)
            .join(Project, Project.user_id == User.id)
            .filter(Project.id == project_id)
            .scalar()
        )
    return (found or {}).get("device")


def describe_gpu() -> dict:
    """``{"gpu": name}``, or ``{"gpu": None, "reason": why not}``.  Loads PyTorch."""
    import torch

    if torch.cuda.is_available():
        return {"gpu": torch.cuda.get_device_name(0), "reason": None}
    if torch.version.cuda is None:
        reason = "The installed version of PyTorch only works on the CPU"
    else:
        reason = "No NVIDIA GPU with a recent driver was found"
    return {"gpu": None, "reason": reason}


@functools.lru_cache(maxsize=1)
def gpu_of_this_computer() -> dict:
    """:func:`describe_gpu` for the server process, which must not load PyTorch itself."""
    try:
        # Spawned like a worker process, so it sees exactly what a worker sees.
        context = multiprocessing.get_context("spawn")
        with ProcessPoolExecutor(1, mp_context=context) as pool:
            return pool.submit(describe_gpu).result()
    except Exception:
        logger.warning("Could not look for a GPU", exc_info=True)
        return {"gpu": None, "reason": "PyTorch could not be started"}


def pick_device(training: bool = False):
    """The ``torch.device`` for what was chosen.  Only training insists on a chosen GPU."""
    import torch

    if _choice != "cpu" and torch.cuda.is_available():
        return torch.device("cuda")
    if _choice == "gpu" and training:
        raise ValueError(f"{describe_gpu()['reason']}. Choose Automatic or CPU in the settings")
    return torch.device("cpu")


def device_name(device) -> str:
    if device.type != "cuda":
        return "CPU"
    import torch

    return torch.cuda.get_device_name(device)
