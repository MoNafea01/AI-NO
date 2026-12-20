"""Node repository."""

import logging
import os

from sqlalchemy import delete, select

from app.core.ids import new_id
from app.core.paths import is_within
from app.db.sql.models.node import Node
from app.db.sql.models.workflow import Workflow

from .base import BaseRepository

logger = logging.getLogger(__name__)


def _remove_artifact(payload: dict | None) -> None:
    """Delete a node's ``.pkl``, but only if it lives in the artifact directory."""
    from app.engine.configs.const_ import SAVING_DIR

    path = (payload or {}).get("node_data")
    if not path or not os.path.exists(str(path)):
        return
    if not is_within(SAVING_DIR, str(path)):
        logger.warning("Refused to remove file outside the artifact dir: %s", path)
        return
    try:
        os.remove(path)
    except OSError as e:
        logger.warning("Failed to remove .pkl %s: %s", path, e)


class NodeRepository(BaseRepository[Node]):
    model = Node

    # ── Read ──────────────────────────────────────────────────────────────

    async def get_by_project(self, project_id: str, skip: int = 0, limit: int = 1000) -> list[Node]:
        async with self.session_factory() as session:
            result = await session.execute(
                select(Node).where(Node.project_id == project_id).offset(skip).limit(limit)
            )
            return list(result.scalars().all())

    async def get_by_workflow(
        self, workflow_id: str, project_id: str | None = None, skip: int = 0, limit: int = 1000
    ) -> list[Node]:
        async with self.session_factory() as session:
            result = await session.execute(
                select(Node)
                .where(Node.workflow_id == workflow_id, Node.project_id == project_id)
                .offset(skip)
                .limit(limit)
            )
            return list(result.scalars().all())

    async def get_by_pk(self, project_id: str, node_id: str) -> Node | None:
        async with self.session_factory() as session:
            result = await session.execute(
                select(Node).where(Node.project_id == project_id, Node.id == node_id)
            )
            return result.scalar_one_or_none()

    async def get_by_node_id(self, node_id: str, project_id: str | None = None) -> Node | None:
        async with self.session_factory() as session:
            query = select(Node).where(Node.id == node_id)
            if project_id is not None:
                query = query.where(Node.project_id == project_id)
            result = await session.execute(query)
            return result.scalar_one_or_none()

    async def get_by_component(
        self, component_id: int, project_id: str | None = None
    ) -> list[Node]:
        async with self.session_factory() as session:
            query = select(Node).where(Node.component_id == component_id)
            if project_id is not None:
                query = query.where(Node.project_id == project_id)
            result = await session.execute(query)
            return list(result.scalars().all())

    async def get_by_node_name(self, node_name: str, project_id: str | None = None) -> Node | None:
        async with self.session_factory() as session:
            query = select(Node).where(Node.node_name == node_name)
            if project_id is not None:
                query = query.where(Node.project_id == project_id)
            result = await session.execute(query)
            return result.scalar_one_or_none()

    # ── Bulk / Clear ──────────────────────────────────────────────────────

    async def clear_project_nodes(self, project_id: str) -> int:
        async with self.session_factory() as session:
            result = await session.execute(delete(Node).where(Node.project_id == project_id))
            await session.commit()
            return result.rowcount

    async def clear_workflow_nodes(self, workflow_id: str, project_id: str | None = None) -> int:
        async with self.session_factory() as session:
            result = await session.execute(
                delete(Node).where(Node.workflow_id == workflow_id, Node.project_id == project_id)
            )
            await session.commit()
            return result.rowcount

    # ── Create ────────────────────────────────────────────────────────────

    async def workflow_in_project(self, workflow_id: str, project_id: str | None) -> bool:
        async with self.session_factory() as session:
            result = await session.execute(
                select(Workflow.id).where(
                    Workflow.id == workflow_id, Workflow.project_id == project_id
                )
            )
            return result.scalar_one_or_none() is not None

    async def upsert_from_payload(self, data: dict) -> Node:
        """Create or update a node from a full payload dict.

        Normalizes legacy field names (``node_id`` → ``id``, ``node_data``
        → ``payload``) before persisting.  Returns the created/updated Node.

        ``payload`` is ignored: it holds a server file path that only the
        engine may set.  A workflow outside the node's project is dropped.
        """
        node_id = data.get("id") or data.get("node_id") or new_id()

        node_name = data.get("node_name", "")
        project_id = data.get("project_id")
        node_type = data.get("type") or data.get("node_type", "general")
        task = data.get("task", "general")
        params = data.get("params", {})
        workflow_id = data.get("workflow_id")
        component_id = data.get("component_id")
        in_ports = data.get("in_ports") or {}
        out_ports = data.get("out_ports") or {}
        gui_meta = data.get("gui_meta") or {}

        if "location_x" in data:
            gui_meta["location_x"] = data["location_x"]
        if "location_y" in data:
            gui_meta["location_y"] = data["location_y"]
        if "displayed_name" in data:
            gui_meta["displayed_name"] = data["displayed_name"]

        if workflow_id is not None and not await self.workflow_in_project(workflow_id, project_id):
            workflow_id = None

        existing = await self.get_by_node_id(node_id, project_id)
        if existing:
            kwargs = dict(
                node_name=node_name,
                type=node_type,
                task=task,
                params=params,
                component_id=component_id,
                workflow_id=workflow_id,
                in_ports=in_ports,
                out_ports=out_ports,
                gui_meta=gui_meta,
                status="pending",
            )
            return await self.update(node_id, **kwargs)
        else:
            return await self.create(
                id=node_id,
                node_name=node_name,
                type=node_type,
                task=task,
                params=params,
                project_id=project_id,
                component_id=component_id,
                workflow_id=workflow_id,
                in_ports=in_ports,
                out_ports=out_ports,
                gui_meta=gui_meta,
                status="pending",
            )

    # ── Delete ────────────────────────────────────────────────────────────

    async def delete_with_files(self, node_id: str, project_id: str | None = None) -> bool:
        """Delete a node and remove its .pkl file."""
        node = await self.get_by_node_id(node_id, project_id)
        if not node:
            return False

        _remove_artifact(node.payload)
        return await self.delete(node_id)

    async def clear_workflow_with_files(
        self, workflow_id: str, project_id: str | None = None
    ) -> int:
        """Delete all nodes for a workflow and remove their .pkl files."""
        nodes = await self.get_by_workflow(workflow_id, project_id)
        for node in nodes:
            _remove_artifact(node.payload)
        return await self.clear_workflow_nodes(workflow_id, project_id)

    async def clear_project_with_files(self, project_id: str) -> int:
        """Delete all nodes + .pkl files for a project."""
        nodes = await self.get_by_project(project_id)
        for node in nodes:
            _remove_artifact(node.payload)
        return await self.clear_project_nodes(project_id)

    # ── Sync (Celery engine layer) ────────────────────────────────────

    @staticmethod
    def sync_get_by_workflow(project_id: str, workflow_id: str) -> list[Node]:
        """Fetch all nodes for a workflow synchronously."""
        from app.engine.repositories.db import get_sync_session

        with get_sync_session() as session:
            return list(
                session.query(Node)
                .filter(
                    Node.project_id == project_id,
                    Node.workflow_id == workflow_id,
                )
                .all()
            )

    @staticmethod
    def sync_set_status(node_id: str, status: str):
        """Set a single node's status synchronously."""
        from app.engine.repositories.db import get_sync_session

        with get_sync_session() as session:
            node = session.query(Node).filter_by(id=node_id).first()
            if node:
                node.status = status
                session.commit()

    @staticmethod
    def sync_set_exec_hash(node_id: str, exec_hash: str | None):
        """Record which execution hash produced the node's current artifact.

        Cleared before executing and set after success, so a matching hash
        always means the file on disk really is that execution's output.
        """
        from app.engine.repositories.db import get_sync_session

        with get_sync_session() as session:
            node = session.query(Node).filter_by(id=node_id).first()
            if node:
                payload = {k: v for k, v in (node.payload or {}).items() if k != "exec_hash"}
                if exec_hash:
                    payload["exec_hash"] = exec_hash
                node.payload = payload
                session.commit()

    @staticmethod
    def sync_reset_status_batch(node_ids: set[str]):
        """Reset a batch of nodes to 'pending'."""
        from app.engine.repositories.db import get_sync_session

        with get_sync_session() as session:
            session.query(Node).filter(Node.id.in_(node_ids)).update(
                {"status": "pending"}, synchronize_session=False
            )
            session.commit()
