"""The server edition's web application: ``uvicorn server.main:app``."""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from prometheus_fastapi_instrumentator import Instrumentator
from slowapi.errors import RateLimitExceeded

from app.application import build_application, open_database
from app.core.auth import get_current_user, may_start_run
from app.core.config import settings
from app.core.web import mount_web_ui

from .endpoints import auth_router
from .security import limit_runs, limiter, rate_limit_exceeded_handler, signed_in_user
from .sync import sync_router
from .tasks import execute_workflow


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    async with open_database(app):
        yield


async def send_to_celery(job: dict) -> None:
    # In a thread and without retries: publishing blocks, and while the
    # broker is down it would otherwise freeze every other request.
    await asyncio.to_thread(execute_workflow.apply_async, kwargs=job, retry=False)


def create_application() -> FastAPI:
    app = build_application(
        lifespan=lifespan,
        submit_run=send_to_celery,
        docs_url="/docs" if settings.debug else None,
        redoc_url="/redoc" if settings.debug else None,
    )
    app.include_router(auth_router, prefix="/api/v1")
    app.include_router(sync_router, prefix="/api/v1")
    # Without the first one the app refuses every request, see ``app/core/auth.py``.
    app.dependency_overrides[get_current_user] = signed_in_user
    app.dependency_overrides[may_start_run] = limit_runs

    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, rate_limit_exceeded_handler)

    Instrumentator(
        should_group_status_codes=True,
        should_ignore_untemplated=True,
        should_respect_env_var=True,
        should_instrument_requests_inprogress=True,
        excluded_handlers=[".*admin.*", "/health", "/metrics"],
        env_var_name="ENABLE_METRICS",
        inprogress_name="fastapi_inprogress",
        inprogress_labels=True,
    ).instrument(app).expose(
        app,
        endpoint="/aino-metrics-secure",
        include_in_schema=False,
        should_gzip=True,
    )

    mount_web_ui(app)
    return app


app = create_application()
