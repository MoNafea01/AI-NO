"""API v1 Router – aggregates all endpoint routers."""

from fastapi import APIRouter

from .endpoints.account import account_router
from .endpoints.components import components_router
from .endpoints.compute import compute_router
from .endpoints.endpoint import endpoint_router, predict_router
from .endpoints.examples import examples_router
from .endpoints.files import files_router
from .endpoints.flows_there import flows_there_router
from .endpoints.folders import folders_router
from .endpoints.health import health_router
from .endpoints.inference import inference_router
from .endpoints.installation import installation_router
from .endpoints.io import io_router
from .endpoints.nodes import nodes_router
from .endpoints.preferences import preferences_router
from .endpoints.projects import projects_router
from .endpoints.public import public_router
from .endpoints.runs_there import runs_there_router
from .endpoints.subflows import subflows_router
from .endpoints.sync import sync_router
from .endpoints.workflows import workflow_router

api_router = APIRouter(prefix="/v1", tags=["v1"])

api_router.include_router(health_router)
api_router.include_router(components_router)
api_router.include_router(compute_router)
api_router.include_router(projects_router)
api_router.include_router(workflow_router)
api_router.include_router(subflows_router)
api_router.include_router(inference_router)
api_router.include_router(nodes_router)
api_router.include_router(io_router)
api_router.include_router(files_router)
api_router.include_router(preferences_router)

# Where models answer programs: on the user's own computer, and on a server that can.
answers_router = APIRouter(prefix="/v1", tags=["v1"])
answers_router.include_router(endpoint_router)
answers_router.include_router(examples_router)
answers_router.include_router(predict_router)

# Only on the user's own computer; a server shows no one its folders.
local_router = APIRouter(prefix="/v1", tags=["v1"])
local_router.include_router(account_router)
local_router.include_router(flows_there_router)
local_router.include_router(folders_router)
local_router.include_router(installation_router)
local_router.include_router(public_router)
local_router.include_router(runs_there_router)
local_router.include_router(sync_router)
