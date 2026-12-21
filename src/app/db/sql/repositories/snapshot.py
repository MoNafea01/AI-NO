"""Workflow snapshot repository — CRUD for undo/redo checkpoints."""

import logging
from datetime import datetime, timezone

from sqlalchemy import select

from app.db.sql.models.workflow import Workflow
from app.db.sql.models.workflow_snapshot import WorkflowSnapshot

from .base import BaseRepository

logger = logging.getLogger(__name__)
MAX_SNAPSHOTS_PER_WORKFLOW = 10


class SnapshotCapacityReachedError(Exception):
    def __init__(self, candidate: WorkflowSnapshot):
        super().__init__("Saving this version requires removing the least recently used version")
        self.candidate = candidate


class WorkflowSnapshotRepository(BaseRepository[WorkflowSnapshot]):
    model = WorkflowSnapshot

    async def get_by_workflow(self, workflow_id: str) -> list[WorkflowSnapshot]:
        async with self.session_factory() as session:
            result = await session.execute(
                select(WorkflowSnapshot)
                .filter_by(workflow_id=workflow_id)
                .order_by(WorkflowSnapshot.last_used_at.desc(), WorkflowSnapshot.created_at.desc())
            )
            return list(result.scalars().all())

    async def get_latest(self, workflow_id: str) -> WorkflowSnapshot | None:
        async with self.session_factory() as session:
            result = await session.execute(
                select(WorkflowSnapshot)
                .filter_by(workflow_id=workflow_id)
                .order_by(WorkflowSnapshot.version.desc())
                .limit(1)
            )
            return result.scalar_one_or_none()

    async def get_by_version(self, workflow_id: str, version: int) -> WorkflowSnapshot | None:
        async with self.session_factory() as session:
            result = await session.execute(
                select(WorkflowSnapshot).filter_by(workflow_id=workflow_id, version=version)
            )
            return result.scalar_one_or_none()

    async def get_previous(self, workflow_id: str, version: int) -> WorkflowSnapshot | None:
        async with self.session_factory() as session:
            result = await session.execute(
                select(WorkflowSnapshot)
                .where(
                    WorkflowSnapshot.workflow_id == workflow_id,
                    WorkflowSnapshot.version < version,
                )
                .order_by(WorkflowSnapshot.version.desc())
                .limit(1)
            )
            return result.scalar_one_or_none()

    async def get_next(self, workflow_id: str, version: int) -> WorkflowSnapshot | None:
        async with self.session_factory() as session:
            result = await session.execute(
                select(WorkflowSnapshot)
                .where(
                    WorkflowSnapshot.workflow_id == workflow_id,
                    WorkflowSnapshot.version > version,
                )
                .order_by(WorkflowSnapshot.version)
                .limit(1)
            )
            return result.scalar_one_or_none()

    async def get_by_id(self, snapshot_id: str) -> WorkflowSnapshot | None:
        async with self.session_factory() as session:
            return await session.get(WorkflowSnapshot, snapshot_id)

    async def delete_snapshot(self, workflow_id: str, snapshot_id: str) -> bool:
        async with self.session_factory() as session:
            snapshot = await session.get(WorkflowSnapshot, snapshot_id)
            if not snapshot or snapshot.workflow_id != workflow_id:
                return False
            workflow = await session.get(Workflow, workflow_id)
            if workflow and workflow.current_version == snapshot.version:
                workflow.current_version = None
            await session.delete(snapshot)
            await session.commit()
            return True

    async def mark_used(self, snapshot_id: str) -> None:
        async with self.session_factory() as session:
            snapshot = await session.get(WorkflowSnapshot, snapshot_id)
            if snapshot:
                snapshot.last_used_at = datetime.now(timezone.utc)
                await session.commit()

    async def create_snapshot(
        self,
        workflow_id: str,
        snapshot: list[dict],
        label: str = None,
        evict_snapshot_id: str | None = None,
    ) -> WorkflowSnapshot:
        """Append a saved version, asking before evicting the least used one."""
        async with self.session_factory() as session:
            result = await session.execute(
                select(WorkflowSnapshot)
                .filter_by(workflow_id=workflow_id)
                .order_by(WorkflowSnapshot.last_used_at, WorkflowSnapshot.created_at)
            )
            existing = list(result.scalars().all())
            if len(existing) >= MAX_SNAPSHOTS_PER_WORKFLOW:
                candidate = existing[0]
                if evict_snapshot_id != candidate.id:
                    raise SnapshotCapacityReachedError(candidate)
                workflow = await session.get(Workflow, workflow_id)
                if workflow and workflow.current_version == candidate.version:
                    workflow.current_version = None
                await session.delete(candidate)

            next_version = max((entry.version for entry in existing), default=0) + 1

            entry = WorkflowSnapshot(
                workflow_id=workflow_id,
                version=next_version,
                snapshot=snapshot,
                label=label,
                last_used_at=datetime.now(timezone.utc),
            )
            session.add(entry)
            await session.flush()

            # Update workflow.current_version
            wf = await session.get(Workflow, workflow_id)
            if wf:
                wf.current_version = next_version

            await session.commit()
            await session.refresh(entry)
            return entry
