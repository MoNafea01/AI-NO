"""The GPU of the worker. Runs happen there, and only it can see what it has."""

import logging
import threading
import time

from fastapi import Request

from app.api.schemas.response import ComputeResponse
from app.core.config import settings
from app.engine.compute import gpu_of_this_computer
from app.engine.repositories.db import get_sync_session

from .models import WorkerGpu

logger = logging.getLogger(__name__)

_THE_ONLY = 1  # with several workers, the one that started last


async def gpu_of_the_worker(request: Request) -> ComputeResponse:
    """Stands in for the app's ``gpu_of_runs``, which looks at this computer."""
    if not settings.can_run:
        return ComputeResponse(reason="The server does not run workflows")
    async with request.app.state.db_client() as session:
        found = await session.get(WorkerGpu, _THE_ONLY)
    if found is None:
        return ComputeResponse(reason="The worker of the server has not started yet")
    return ComputeResponse(gpu=found.gpu, reason=found.reason)


def record_gpu() -> None:
    found = gpu_of_this_computer()
    with get_sync_session() as session:
        try:
            session.merge(WorkerGpu(id=_THE_ONLY, **found))
            session.commit()
        finally:
            session.get_bind().dispose()  # a process forked later must not share the connection


def _keep_trying(tries: int = 30, wait: float = 10) -> None:
    for left in reversed(range(tries)):
        try:
            return record_gpu()
        except Exception as e:  # the API may still be making the tables
            if left:
                time.sleep(wait)
            else:
                logger.warning("Could not tell the server about the GPU: %s", e)


def start_recording() -> None:
    """Aside, so that the worker takes runs meanwhile."""
    threading.Thread(target=_keep_trying, name="record-gpu", daemon=True).start()
