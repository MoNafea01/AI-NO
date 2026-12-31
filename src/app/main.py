"""The web application on the user's computer. Start it with ``python -m app.local``."""

import asyncio
import os
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api import answers_router_v1, local_router_v1
from app.application import build_application, open_database
from app.core import storage
from app.core.config import settings
from app.core.web import mount_web_ui
from app.db.sql.repositories.endpoint import EndpointRepository
from app.db.sql.setup import prepare_local_database
from app.services.inference.monitoring import monitor
from app.services.inference.public import public
from app.services.inference.serving import serving
from app.services.local_edition import LocalOnlyMiddleware, prepare_local_content
from app.services.local_runner import local_runner
from app.services.sync import sync
from app.services.torch_process import torch_processes
from app.services.torch_setup import may_quit, torch_setup
from app.services.updates import updates


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    os.makedirs(settings.local_data_dir, exist_ok=True)
    await asyncio.to_thread(prepare_local_database, settings.database_url(use_async=False))
    async with open_database(app):
        await prepare_local_content(app.state.db_client)
        await asyncio.to_thread(local_runner.start)
        endpoints = await EndpointRepository(app.state.db_client).running()
        await asyncio.to_thread(serving.start, endpoints)
        monitor.start()
        public.start(app.state.db_client)
        await asyncio.to_thread(torch_setup.resume)
        if may_quit():
            updates.start()
        sync.start(app.state.db_client)
        yield
        await public.stop()
        await sync.stop()
        torch_setup.pause()
        updates.cancel()
        await asyncio.to_thread(torch_processes.close, now=True)
        await asyncio.to_thread(serving.stop)
        await asyncio.to_thread(monitor.stop)
        await asyncio.to_thread(local_runner.stop)


async def run_here(job: dict) -> None:
    local_runner.submit(**job)


storage.on_removed += [serving.forget, public.forget]


def create_application() -> FastAPI:
    app = build_application(
        lifespan=lifespan,
        submit_run=run_here,
        redoc_url="/redoc" if settings.debug else None,
    )
    app.include_router(local_router_v1, prefix="/api")
    app.include_router(answers_router_v1, prefix="/api")
    app.add_middleware(LocalOnlyMiddleware)  # last added, so it runs first
    mount_web_ui(app)
    return app


app = create_application()
