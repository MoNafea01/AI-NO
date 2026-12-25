"""Node repository."""

import logging
import os

from sqlalchemy import delete, select

from app.core.catalog import title
from app.core.paths import is_within
from app.db.sql.models.node import Node
from app.db.sql.models.workflow import Workflow

from .base import BaseRepository

logger = logging.getLogger(__name__)


def remove_artifact(payload: dict | None) -> None:
    """Delete a node's ``.pkl``, but only if it lives in the artifact directory."""
    from app.engine import seen
    from app.engine.configs.const_ import SAVING_DIR

    path = (payload or {}).get("node_data")
    if not path or not os.path.exists(str(path)):
        return
    if not is_within(SAVING_DIR, str(path)):
        logger.warning("Refused to remove file outside the artifact dir: %s", path)
        return
    try:
        os.remove(path)
        seen.remove_beside(str(path))
    except OSError as e:
        logger.warning("Failed to remove .pkl %s: %s", path, e)


class NodeRepository(BaseRepository[Node]):
    model = Node

    # ── Read ──────────────────────────────────────────────────────────────

    async def get_by_project(self, project_id: str, skip: int = 0, limit: int = 1000) -> list[Node]:
        async with self.session_factory() as session:
            result = await session.execute(
                select(Node)
                .where(Node.project_id == project_id)
                .order_by(Node.id)
                .offset(skip)
                .limit(limit)
            )
            return list(result.scalars().all())

    async def get_by_workflow(
        self, workflow_id: str, project_id: str | None = None, skip: int = 0, limit: int = 1000
    ) -> list[Node]:
        async with self.session_factory() as session:
            result = await session.execute(
                select(Node)
                .where(Node.workflow_id == workflow_id, Node.project_id == project_id)
                .order_by(Node.id)
                .offset(skip)
                .limit(limit)
            )
            return list(result.scalars().all())

    async def get_by_node_id(self, node_id: str, project_id: str | None = None) -> Node | None:
        async with self.session_factory() as session:
            query = select(Node).where(Node.id == node_id)
            if project_id is not None:
                query = query.where(Node.project_id == project_id)
            result = await session.execute(query)
            return result.scalar_one_or_none()

    async def titles(self, node_ids: list[str]) -> dict[str, str]:
        """What to call these nodes, by id."""
        async with self.session_factory() as session:
            rows = await session.execute(
                select(Node.id, Node.node_name, Node.gui_meta).where(Node.id.in_(node_ids))
            )
            return {i: title(name, (look or {}).get("displayed_name")) for i, name, look in rows}

    async def get_inside(self, frame_id: str) -> list[Node]:
        """The nodes of a subflow used in a workflow."""
        async with self.session_factory() as session:
            result = await session.execute(
                select(Node).where(Node.parent_id == frame_id).order_by(Node.id)
            )
            return list(result.scalars().all())

    async def update_many(self, project_id: str, edits: dict, changes) -> list[str]:
        """Change several nodes of a project together; returns the ids of those that exist.

        ``changes`` gives the new values of a node from the node and its edit.
        """
        async with self.session_factory() as session:
            rows = await session.execute(
                select(Node).where(Node.project_id == project_id, Node.id.in_(edits))
            )
            nodes = list(rows.scalars())
            for node in nodes:
                for name, value in changes(node, edits[node.id]).items():
                    setattr(node, name, value)
            await session.commit()
            return [n.id for n in nodes]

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

    # ── Delete ────────────────────────────────────────────────────────────

    async def delete_with_files(self, node_id: str, project_id: str | None = None) -> bool:
        """Delete a node and remove its .pkl file."""
        node = await self.get_by_node_id(node_id, project_id)
        if not node:
            return False

        for row in (node, *await self.get_inside(node_id)):
            remove_artifact(row.payload)
        return await self.delete(node_id)

    async def clear_workflow_with_files(
        self, workflow_id: str, project_id: str | None = None
    ) -> int:
        """Delete all nodes for a workflow and remove their .pkl files."""
        nodes = await self.get_by_workflow(workflow_id, project_id)
        for node in nodes:
            remove_artifact(node.payload)
        return await self.clear_workflow_nodes(workflow_id, project_id)

    async def clear_project_with_files(self, project_id: str) -> int:
        """Delete all nodes + .pkl files for a project."""
        nodes = await self.get_by_project(project_id)
        for node in nodes:
            remove_artifact(node.payload)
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
                .order_by(Node.id)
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
    def sync_set_exec_hash(
        node_id: str,
        exec_hash: str | None,
        inputs: dict | None = None,
        seconds: float | None = None,
    ):
        """Record which execution hash produced the node's current artifact.

        Cleared before executing and set after success, so a matching hash
        always means the file on disk really is that execution's output.
        ``inputs`` is what the hash was made of; the last one stays when the hash is cleared.
        ``seconds`` is how long it took.
        """
        from app.engine.repositories.db import get_sync_session

        with get_sync_session() as session:
            node = session.query(Node).filter_by(id=node_id).first()
            if node:
                payload = {
                    k: v
                    for k, v in (node.payload or {}).items()
                    if k not in ("exec_hash", "seconds")
                }
                if exec_hash:
                    payload["exec_hash"] = exec_hash
                if inputs is not None:
                    payload["exec_inputs"] = inputs
                if seconds is not None:
                    payload["seconds"] = seconds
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
