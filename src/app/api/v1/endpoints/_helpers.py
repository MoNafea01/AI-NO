"""Shared helpers for endpoint rewrite — registry-aware node creation."""

import asyncio
import copy
import logging

from fastapi import HTTPException, Request
from fastapi.encoders import jsonable_encoder

from app.core.ids import Id
from app.core.ports import remap_port_refs
from app.db.sql.repositories.node import NodeRepository
from app.db.sql.repositories.workflow import WorkflowRunRepository, WorkflowStepRepository
from app.engine.configs.ports import key_of
from app.engine.repositories.execution import EnginePersistence
from app.services.subflows.update import unpack_strays

from ...schemas.response import NodeResponse, NodeResultResponse

logger = logging.getLogger(__name__)


_INTERNAL = {"preview", "exec_inputs", "seconds", "columns", "classes"}


def node_response(node) -> NodeResponse:
    """The public view of a node; its preview is served by ``/nodes/{id}/result``."""
    gui_meta = node.gui_meta or {}
    return NodeResponse(
        id=node.id,
        node_name=node.node_name,
        message=gui_meta.get("message", "Done"),
        payload={k: v for k, v in (node.payload or {}).items() if k not in _INTERNAL},
        params=node.params,
        task=node.task,
        type=node.type,
        project_id=node.project_id,
        workflow_id=node.workflow_id,
        parent_id=node.parent_id,
        origin_id=node.origin_id,
        gui_meta=gui_meta,
        in_ports=node.in_ports or {},
        status=node.status,
        created_at=node.created_at,
        updated_at=node.updated_at,
    )


def build_snapshot(node) -> dict:
    """Build a snapshot entry from a Node, excluding execution data."""
    return {
        "id": node.id,
        "node_name": node.node_name,
        "params": node.params or {},
        "in_ports": node.in_ports or {},
        "gui_meta": node.gui_meta or {},
        "parent_id": node.parent_id,
        "origin_id": node.origin_id,
    }


async def node_result(request: Request, node) -> NodeResultResponse:
    payload = node.payload or {}
    error = None
    if node.status in ("failed", "skipped"):
        step = await WorkflowStepRepository(request.app.state.db_client).latest_for_node(node.id)
        error = step.error if step else None
    outputs = [
        {**o, "port": key_of(node.node_name, o["port"], node.params)}
        for o in payload.get("preview") or []
    ]
    return NodeResultResponse(
        node_id=node.id,
        status=node.status,
        message=payload.get("message") or "",
        error=error,
        stale=bool(outputs) and node.status != "completed",
        seconds=payload.get("seconds"),
        outputs=outputs,
    )


# How the editor draws a node, besides its name and place.
_LOOK = ("input_group", "output_group", "direction", "input_order", "output_order", "marked_inputs")


async def create_pending_node(
    request: Request,
    node_name: str,
    body_data: dict,
    project_id: Id | None = None,
    workflow_id: Id | None = None,
) -> NodeResponse:
    """Unified node creation with registry lookup, defaults merge, and validation.

    Builds ``gui_meta`` (displayed_name, position) so the node is immediately
    usable in the visual editor.
    """
    from app.db.sql.repositories.node import NodeRepository
    from app.engine.configs.registry import resolve_node
    from app.engine.validation import validate_params

    entry = resolve_node(node_name)
    if not entry:
        raise HTTPException(status_code=404, detail=f"Unknown node: '{node_name}'")

    node_type = entry["node_type"]
    defaults = copy.deepcopy(entry["defaults"])  # its lists belong to the catalog
    metadata = entry["metadata"]

    # Merge: defaults ← user params ← metadata
    user_params = body_data.get("params") or {}
    params = {**defaults, **user_params, **metadata}

    selected_output = body_data.get("selected_output")
    if selected_output:
        params["selected_output"] = selected_output

    # Validate
    errors = validate_params(node_type, params)
    if errors:
        raise HTTPException(status_code=400, detail="; ".join(errors))

    project_id = project_id or body_data.get("project_id")
    workflow_id = workflow_id or body_data.get("workflow_id")

    # gui_meta
    displayed_name = body_data.get("displayed_name") or node_name
    location_x = body_data.get("location_x", 0.0)
    location_y = body_data.get("location_y", 0.0)
    message = body_data.get("message", "Done")

    gui_meta = {
        "displayed_name": displayed_name,
        "location_x": float(location_x),
        "location_y": float(location_y),
    }
    for key in _LOOK:
        if body_data.get(key) is not None:
            gui_meta[key] = body_data[key]

    # Ports
    in_ports = body_data.get("in_ports") or {}

    repo = NodeRepository(request.app.state.db_client)
    node = await repo.create(
        params=params,
        project_id=project_id,
        workflow_id=workflow_id,
        node_name=node_name,
        gui_meta=gui_meta,
        in_ports=in_ports,
        status="pending",
    )
    response = node_response(node)
    response.message = message
    return response


async def replace_canvas(
    request: Request, project_id: str, workflow_id: str, entries: list[dict], ids: dict[str, str]
) -> None:
    """Put these nodes (as of ``build_snapshot``) in the place of a workflow's, under these ``ids``.

    Those there now are deleted with their results.
    """
    node_repo = NodeRepository(request.app.state.db_client)
    for node in await node_repo.get_by_project(project_id):
        if node.workflow_id == workflow_id:
            await node_repo.delete_with_files(node.id, project_id)
    # A subflow's frame goes first, as the nodes in it refer to it.
    for entry in sorted(entries, key=lambda e: e.get("parent_id") is not None):
        await node_repo.create(
            id=ids[entry["id"]],
            node_name=entry["node_name"],
            params=entry.get("params", {}),
            project_id=project_id,
            workflow_id=workflow_id,
            in_ports=remap_port_refs(entry.get("in_ports", {}), ids),
            gui_meta=entry.get("gui_meta", {}),
            parent_id=ids.get(entry.get("parent_id")),
            origin_id=entry.get("origin_id"),
            status="pending",
        )
    await unpack_strays(request.app.state.db_client, project_id)
    await asyncio.to_thread(EnginePersistence.cache_invalidate_workflow, workflow_id)


async def nodes_in_use(request: Request, project_id: str) -> set[str]:
    """The nodes of a project that are being run, with all that is connected to them."""
    return await WorkflowRunRepository(request.app.state.db_client).nodes_in_use(project_id)


def running_error() -> HTTPException:
    return HTTPException(
        status_code=409, detail="This flow is running. Wait until it ends, or stop it"
    )


async def require_no_run(request: Request, *places) -> None:
    """What is deleted takes its runs along, while the worker still writes to them."""
    if await WorkflowRunRepository(request.app.state.db_client).running_in(*places):
        raise HTTPException(
            status_code=409, detail="A workflow is running. Wait until it ends, or stop it"
        )


async def require_not_running(request: Request, project_id: str, node_ids: set[str]) -> None:
    """A run works with the nodes as they were when it began, so changing them would not match its results."""
    if node_ids & await nodes_in_use(request, project_id):
        raise running_error()


async def read_body(request: Request, limit: int) -> bytes:
    body = bytearray()
    async for part in request.stream():
        body += part
        if len(body) > limit:
            raise HTTPException(
                status_code=413, detail=f"Send at most {limit // 1024**2} MB at once"
            )
    return bytes(body)


async def engine_call(call, *args, **kwargs):
    """Run a function that opens results; what is wrong becomes a response."""
    from app.engine.exceptions import EngineError, SavedNodeError
    from app.engine.repositories.saved import NameTakenError, UsedElsewhereError
    from app.services.torch_process import with_torch

    try:
        return await asyncio.to_thread(with_torch, call, *args, **kwargs)
    except SavedNodeError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except UsedElsewhereError as exc:
        detail = {"message": str(exc), "used_in": exc.used_in}
        raise HTTPException(status_code=409, detail=jsonable_encoder(detail)) from exc
    except NameTakenError as exc:
        detail = {"message": str(exc), "by_saver": exc.by_saver, "suggestion": exc.suggestion}
        raise HTTPException(status_code=409, detail=detail) from exc
    except EngineError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
