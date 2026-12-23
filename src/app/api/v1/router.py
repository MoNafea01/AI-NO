"""API v1 Router – aggregates all endpoint routers."""

from fastapi import APIRouter

from app.core.config import settings

from .endpoints.auth import auth_router
from .endpoints.components import components_router
from .endpoints.compute import compute_router
from .endpoints.files import files_router
from .endpoints.folders import folders_router
from .endpoints.health import health_router
from .endpoints.installation import installation_router
from .endpoints.io import io_router
from .endpoints.nodes import nodes_router
from .endpoints.preferences import preferences_router
from .endpoints.projects import projects_router
from .endpoints.subflows import subflows_router
from .endpoints.workflows import workflow_router

api_router = APIRouter(prefix="/v1", tags=["v1"])

if not settings.is_local:  # the local edition has one user and no accounts
    api_router.include_router(auth_router)
api_router.include_router(health_router)
api_router.include_router(components_router)
api_router.include_router(compute_router)
api_router.include_router(projects_router)
api_router.include_router(workflow_router)
api_router.include_router(subflows_router)
api_router.include_router(nodes_router)
api_router.include_router(io_router)
api_router.include_router(files_router)
api_router.include_router(preferences_router)
if settings.is_local:  # the user's own computer; a server shows no one its folders
    api_router.include_router(folders_router)
    api_router.include_router(installation_router)
