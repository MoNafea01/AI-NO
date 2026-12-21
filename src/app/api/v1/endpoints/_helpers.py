"""Shared helpers for endpoint rewrite — registry-aware node creation."""

import logging

from fastapi import HTTPException, Request

from app.core.ids import Id
from app.db.sql.repositories.workflow import WorkflowStepRepository

from ...schemas.response import NodeResponse, NodeResultResponse

logger = logging.getLogger(__name__)


def node_response(node) -> NodeResponse:
    """The public view of a node; its preview is served by ``/nodes/{id}/result``."""
    gui_meta = node.gui_meta or {}
    return NodeResponse(
        id=node.id,
        node_name=node.node_name,
        message=gui_meta.get("message", "Done"),
        payload={k: v for k, v in (node.payload or {}).items() if k != "preview"},
        params=node.params,
        task=node.task,
        type=node.type,
        project_id=node.project_id,
        workflow_id=node.workflow_id,
        component_id=node.component_id,
        gui_meta=gui_meta,
        in_ports=node.in_ports or {},
        out_ports=node.out_ports or {},
        status=node.status,
        created_at=node.created_at,
        updated_at=node.updated_at,
    )


async def node_result(request: Request, node) -> NodeResultResponse:
    payload = node.payload or {}
    error = None
    if node.status in ("failed", "skipped"):
        step = await WorkflowStepRepository(request.app.state.db_client).latest_for_node(node.id)
        error = step.error if step else None
    outputs = payload.get("preview") or []
    return NodeResultResponse(
        node_id=node.id,
        status=node.status,
        message=payload.get("message") or "",
        error=error,
        stale=bool(outputs) and node.status != "completed",
        outputs=outputs,
    )


async def create_pending_node(
    request: Request,
    node_name: str,
    body_data: dict,
    project_id: Id | None = None,
    workflow_id: Id | None = None,
) -> NodeResponse:
    """Unified node creation with registry lookup, defaults merge, and validation.

    Resolves ``component_id`` from the ``components`` table and builds
    ``gui_meta`` (displayed_name, position) so the node is immediately
    usable in the visual editor.
    """
    from app.db.sql.repositories.component import ComponentRepository
    from app.db.sql.repositories.node import NodeRepository
    from app.engine.configs.registry import resolve_node
    from app.engine.validation import validate_params

    entry = resolve_node(node_name)
    if not entry:
        raise HTTPException(status_code=404, detail=f"Unknown node: '{node_name}'")

    node_type = entry["node_type"]
    task = entry["task"]
    defaults = entry["defaults"]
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
    for key in ("input_group", "output_group", "direction"):
        if body_data.get(key) is not None:
            gui_meta[key] = body_data[key]

    # Resolve component_id from the components table (NULL until the catalog is synced)
    component_id = None
    try:
        comp_repo = ComponentRepository(request.app.state.db_client)
        comp = await comp_repo.get_by_name(node_name)
        if comp:
            component_id = int(comp.id)
    except Exception:
        logger.warning("Failed to resolve component_id from DB for node_name=%s", node_name)

    # Ports
    in_ports = body_data.get("in_ports") or {}
    out_ports = body_data.get("out_ports") or {}

    repo = NodeRepository(request.app.state.db_client)
    node = await repo.create(
        type=node_type,
        task=task,
        params=params,
        project_id=project_id,
        workflow_id=workflow_id,
        node_name=node_name,
        gui_meta=gui_meta,
        component_id=component_id,
        in_ports=in_ports,
        out_ports=out_ports,
        status="pending",
    )
    response = node_response(node)
    response.message = message
    return response
