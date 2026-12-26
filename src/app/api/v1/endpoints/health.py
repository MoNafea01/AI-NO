"""Health check endpoint."""

from fastapi import APIRouter

from app.core.config import settings
from app.engine.compute import torch_dir

health_router = APIRouter(tags=["health"])


@health_router.get("/health")
async def health_check():
    return {
        "status": "ok",
        "service": "AI-NO",
        "mode": "local" if settings.is_local else "cloud",
        "installed": bool(torch_dir()),
        "version": settings.app_version,
        "build": settings.build,
        "can_run": settings.can_run,
        "can_serve": settings.can_serve,
        "can_upload": settings.can_upload,
    }
