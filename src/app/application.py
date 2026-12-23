"""The parts of the web application that a user's computer and the server share."""

from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api import router_v1
from app.core.config import settings
from app.core.logging import configure_logging
from app.core.middleware import (
    APIVersionMiddleware,
    RequestLoggingMiddleware,
    SecurityHeadersMiddleware,
)
from app.db.sql.setup import make_async_engine

configure_logging()


@asynccontextmanager
async def open_database(app: FastAPI) -> AsyncGenerator[None, None]:
    """``app.state.db_client``, which every endpoint uses, while the application runs."""
    app.state.db_engine = make_async_engine(settings.database_url(use_async=True))
    app.state.db_client = async_sessionmaker(
        app.state.db_engine, class_=AsyncSession, expire_on_commit=False
    )
    try:
        yield
    finally:
        await app.state.db_engine.dispose()


def build_application(
    *, lifespan, submit_run: Callable[[dict], Awaitable[None]], **options
) -> FastAPI:
    """``submit_run`` hands the job of a new run to whatever carries it out."""
    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description="AI-NO: Node-Based Machine Learning Workflow System",
        debug=settings.debug,
        lifespan=lifespan,
        **options,
    )
    app.state.submit_run = submit_run

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=settings.cors_allow_credentials,
        allow_methods=settings.cors_allow_methods,
        allow_headers=settings.cors_allow_headers,
    )
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(RequestLoggingMiddleware)
    app.add_middleware(APIVersionMiddleware, version=settings.app_version)

    app.include_router(router_v1, prefix="/api")
    return app
