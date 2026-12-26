"""The web application that also answers programs with models: ``uvicorn server.serving:app``.

It has everything of ``main.py`` and the endpoints of inference flows. Only ever run one process
of it: the models, and the numbers for Monitoring that are not written yet, are in its memory.
``main.py`` can have several, so nginx sends what is about inference here and the rest there.
"""

import asyncio
import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api import answers_router_v1
from app.application import open_database
from app.db.sql.repositories.endpoint import EndpointRepository
from app.services.inference.monitoring import monitor
from app.services.inference.serving import serving

from .application import create_application
from .model_process import run

logger = logging.getLogger(__name__)

_LOOKS = 60  # seconds


async def _forget_deleted(app: FastAPI) -> None:
    """Free the models of flows that were deleted, which another process does.

    They do not answer any more anyway: each request looks for its key in the database.
    """
    while True:
        await asyncio.sleep(_LOOKS)
        try:
            gone = await EndpointRepository(app.state.db_client).deleted(serving.flows())
        except Exception:
            logger.warning("Could not look for deleted flows", exc_info=True)
            continue
        for flow_id in gone:
            await asyncio.to_thread(serving.forget, flow_id)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    async with open_database(app):
        serving.target = run
        endpoints = await EndpointRepository(app.state.db_client).running()
        await asyncio.to_thread(serving.start, endpoints)
        monitor.start()
        looking = asyncio.create_task(_forget_deleted(app))
        yield
        looking.cancel()
        await asyncio.to_thread(serving.stop)
        await asyncio.to_thread(monitor.stop)


app = create_application(lifespan, answers_router_v1)
