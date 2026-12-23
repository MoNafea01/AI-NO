"""Where networks are trained: on the processor (CPU) or on an NVIDIA GPU.

PyTorch is imported inside the functions, so the API can import this module.
"""

import functools
import importlib.util
import logging
import multiprocessing
import os
import re
import sys
from concurrent.futures import ProcessPoolExecutor

from app.engine.exceptions import ConfigurationError

logger = logging.getLogger(__name__)

DEVICES = ("auto", "cpu", "gpu")
_choice = "auto"
_torch_dll_handles: list = []


# ── Finding PyTorch ───────────────────────────────────────────────────


def torch_dir() -> str:
    """Where an installed AI-NO keeps PyTorch; empty in any other copy."""
    return os.environ.get("AINO_TORCH_DIR", "")


def active_torch() -> str:
    """The folder of the version in use, in :func:`torch_dir`; empty if there is none."""
    try:
        with open(os.path.join(torch_dir(), "active.txt"), encoding="utf-8") as file:
            name = file.read().strip()
    except OSError:
        return ""
    return name if name and os.path.isdir(os.path.join(torch_dir(), name)) else ""


def installed_torch() -> str | None:
    """``"cpu"`` or ``"gpu"``; None if there is no PyTorch.  Does not load it."""
    if torch_dir():
        return active_torch().partition("-")[0] or None
    spec = importlib.util.find_spec("torch")
    if spec is None or not spec.origin:
        return None
    try:
        with open(os.path.join(os.path.dirname(spec.origin), "version.py"), encoding="utf-8") as f:
            return "cpu" if re.search(r"^cuda\b.*= None$", f.read(), re.M) else "gpu"
    except OSError:
        return "cpu"


def add_torch() -> None:
    """Let this process import the version in use.  Our own libraries go before its copies."""
    if name := active_torch():
        folder = os.path.join(torch_dir(), name)
        sys.path.append(folder)
        if os.name == "nt":
            _add_cuda(os.path.join(folder, "nvidia"))


def _add_cuda(folder: str) -> None:
    """Let Windows find NVIDIA's libraries, which are not next to PyTorch's own.

    ``add_dll_directory`` is enough to import PyTorch.  cuDNN opens its other parts itself, and only
    looks in ``PATH``; without it the process is closed at the first convolution.
    """
    places = [
        p for p, _, files in os.walk(folder) if any(f.lower().endswith(".dll") for f in files)
    ]
    known = os.environ.get("PATH", "").split(os.pathsep)
    for place in places:
        if place not in known:
            _torch_dll_handles.append(os.add_dll_directory(place))
            known.insert(0, place)
    os.environ["PATH"] = os.pathsep.join(known)


def need_torch() -> None:
    try:
        import torch  # noqa: F401
    except ImportError as e:
        if e.name != "torch":
            raise
        raise ConfigurationError(
            "Neural networks need PyTorch, which is not installed. Install it in Settings"
        ) from None


# ── Choosing the device ───────────────────────────────────────────────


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


def _look_for_gpu() -> dict:
    add_torch()
    return describe_gpu()


def describe_gpu() -> dict:
    """``{"gpu": name}``, or ``{"gpu": None, "reason": why not}``.  Loads PyTorch."""
    try:
        import torch
    except ModuleNotFoundError:
        return {"gpu": None, "reason": "PyTorch is not installed"}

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
            return pool.submit(_look_for_gpu).result()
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
