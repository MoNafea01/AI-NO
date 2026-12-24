"""Work with networks for the server process, which an installed AI-NO keeps free of PyTorch.

PyTorch takes seconds to load and a lot of memory, and on Windows it cannot be replaced or
removed while a process uses it.
"""

import multiprocessing
from concurrent.futures import ProcessPoolExecutor

from app.core.config import settings
from app.engine import compute
from app.engine.exceptions import TorchMissingError


def _start() -> None:
    from app.services.local_runner import log_to_file

    log_to_file(settings.local_data_dir)
    compute.add_torch()


def with_torch(call, *args, **kwargs):
    """``call(...)``, in a process of its own if it turns out to need PyTorch."""
    try:
        return call(*args, **kwargs)
    except TorchMissingError:
        if not compute.active_torch():
            raise
    context = multiprocessing.get_context("spawn")
    with ProcessPoolExecutor(1, mp_context=context, initializer=_start) as pool:
        return pool.submit(call, *args, **kwargs).result()
