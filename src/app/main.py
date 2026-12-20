"""Main FastAPI application."""

import os

# Suppress TensorFlow warnings before any TF import
os.environ["TF_CPP_MIN_LOG_LEVEL"] = "3"
os.environ["TF_ENABLE_ONEDNN_OPTS"] = "0"

import asyncio
import sys
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from prometheus_fastapi_instrumentator import Instrumentator
from slowapi.errors import RateLimitExceeded
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

# Ensure app package is importable
project_root = Path(__file__).parent.parent
if str(project_root) not in sys.path:
    sys.path.insert(0, str(project_root))

from app.api import router_v1
from app.core.config import settings
from app.core.logging import configure_logging, get_logger
from app.core.middleware import (
    APIVersionMiddleware,
    RequestLoggingMiddleware,
    SecurityHeadersMiddleware,
)
from app.core.security import limiter, rate_limit_exceeded_handler
from app.core.web import mount_web_ui
from app.db.sql.setup import make_async_engine, prepare_local_database
from app.services.local_edition import LocalOnlyMiddleware, prepare_local_content
from app.services.local_runner import local_runner

# Configure logging
configure_logging()
logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Lifespan context manager for startup and shutdown."""
    # ── Startup ──
    if settings.is_local:
        os.makedirs(settings.local_data_dir, exist_ok=True)
        await asyncio.to_thread(prepare_local_database, settings.database_url(use_async=False))
    app.state.db_engine = make_async_engine(settings.database_url(use_async=True))
    app.state.db_client = async_sessionmaker(
        app.state.db_engine, class_=AsyncSession, expire_on_commit=False
    )
    if settings.is_local:
        await prepare_local_content(app.state.db_client)
        await asyncio.to_thread(local_runner.start)
    logger.info("✅ Database ready")

    yield

    # ── Shutdown ──
    if settings.is_local:
        await asyncio.to_thread(local_runner.stop)
    await app.state.db_engine.dispose()
    logger.info("🔌 Database connections closed")


def create_application() -> FastAPI:
    """Create and configure the FastAPI application."""
    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description="AI-NO: Node-Based Machine Learning Workflow System",
        debug=settings.debug,
        lifespan=lifespan,
        docs_url="/docs" if settings.debug or settings.is_local else None,
        redoc_url="/redoc" if settings.debug else None,
    )

    # Rate limiter
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, rate_limit_exceeded_handler)

    # CORS
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=settings.cors_allow_credentials,
        allow_methods=settings.cors_allow_methods,
        allow_headers=settings.cors_allow_headers,
    )

    # Custom middleware
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(RequestLoggingMiddleware)
    app.add_middleware(APIVersionMiddleware, version=settings.app_version)
    if settings.is_local:
        app.add_middleware(LocalOnlyMiddleware)  # last added, so it runs first

    # API routes
    app.include_router(router_v1, prefix="/api")

    # Prometheus metrics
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


# Application instance
app = create_application()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        port=8000,
        reload=settings.debug,
        log_level=settings.log_level.lower(),
    )
