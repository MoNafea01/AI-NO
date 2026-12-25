"""Workflow repository — async CRUD for API layer,
sync helpers for Celery engine layer."""

import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, or_, select, update
from sqlalchemy.orm import selectinload

from app.core.catalog import SUBFLOW_FRAME
from app.core.config import settings
from app.core.ids import new_id
from app.core.ports import remap_port_refs
from app.db.sql.models.node import Node
from app.db.sql.models.project import Project
from app.db.sql.models.workflow import Workflow, WorkflowRun, WorkflowStep
from app.engine.dag import flows_to_run

from .base import BaseRepository

logger = logging.getLogger(__name__)

# How long past the task time limit a run may still look alive.
_STALE_GRACE_SECONDS = 60
ACTIVE_RUN = ("pending", "running", "cancelling")
KEPT_RUNS = 50  # of each workflow


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _lock_workflow(workflow_id: str):
    """A statement that makes transactions starting runs of a workflow take turns.

    An update that changes nothing, because SQLite has no ``SELECT … FOR UPDATE``:
    there any write locks the database, elsewhere this one locks the row.
    """
    return (
        update(Workflow)
        .where(Workflow.id == workflow_id)
        .values(updated_at=Workflow.updated_at)
        .execution_options(synchronize_session=False)
    )


class WorkflowRepository(BaseRepository[Workflow]):
    model = Workflow

    async def get_by_project(self, project_id: str) -> list[Workflow]:
        if project_id is None:
            return []
        statement = select(Workflow).where(Workflow.project_id == project_id).order_by(Workflow.id)
        async with self.session_factory() as session:
            result = await session.execute(statement)
            return list(result.scalars().all())

    async def get_for_project(self, workflow_id: str, project_id: str) -> Workflow | None:
        """Fetch a workflow only if it belongs to ``project_id``."""
        async with self.session_factory() as session:
            result = await session.execute(
                select(Workflow).where(
                    Workflow.id == workflow_id, Workflow.project_id == project_id
                )
            )
            return result.scalar_one_or_none()

    async def clone_workflow(
        self, workflow_id: str, new_name: str = None, new_description: str | None = None
    ) -> Workflow | None:
        """Deep-copy a workflow and all its nodes, generating new node IDs.

        The copy keeps the original's description unless it is given one.
        """
        async with self.session_factory() as session:
            original = await session.get(Workflow, workflow_id)
            if not original:
                return None

            new_wf = Workflow(
                project_id=original.project_id,
                name=new_name or f"{original.name} (copy)",
                description=original.description if new_description is None else new_description,
            )
            session.add(new_wf)
            await session.flush()

            nodes_result = await session.execute(
                select(Node).where(Node.workflow_id == workflow_id).order_by(Node.id)
            )

            old_to_new: dict[str, str] = {}
            new_nodes: list[tuple[Node, str]] = []

            for node in nodes_result.scalars().all():
                copy_id = new_id()
                old_to_new[node.id] = copy_id
                new_nodes.append((node, copy_id))

            # A subflow's frame goes first, as the nodes in it refer to it.
            new_nodes.sort(key=lambda pair: pair[0].parent_id is not None)
            for node, copy_id in new_nodes:
                new_node = Node(
                    id=copy_id,
                    node_name=node.node_name,
                    params=node.params,
                    project_id=node.project_id,
                    workflow_id=new_wf.id,
                    in_ports=remap_port_refs(node.in_ports, old_to_new),
                    gui_meta=node.gui_meta,
                    parent_id=old_to_new.get(node.parent_id),
                    origin_id=node.origin_id,
                )
                session.add(new_node)
                if node.node_name == SUBFLOW_FRAME:
                    await session.flush()

            await session.commit()
            await session.refresh(new_wf)
            return new_wf


class RunInProgressError(Exception):
    """The workflow already has an active run."""

    def __init__(self, run_id: str):
        super().__init__(f"This workflow is already being run (run {run_id})")
        self.run_id = run_id


class WorkflowRunRepository(BaseRepository[WorkflowRun]):
    model = WorkflowRun

    async def get_by_workflow(self, workflow_id: str, limit: int = KEPT_RUNS) -> list[WorkflowRun]:
        async with self.session_factory() as session:
            result = await session.execute(
                select(WorkflowRun)
                .where(WorkflowRun.workflow_id == workflow_id)
                .order_by(WorkflowRun.id.desc())
                .limit(limit)
            )
            return list(result.scalars().all())

    async def recent(self, user_id: str, limit: int) -> list[tuple[WorkflowRun, str, Project]]:
        """The latest runs of a user, with the name of the workflow and its project.

        Not those that had nothing to do, nor what an inference flow was tried with.
        """
        # What the steps gave can be large, and is not needed.
        steps = selectinload(WorkflowRun.steps).load_only(
            WorkflowStep.node_id, WorkflowStep.status, WorkflowStep.error, WorkflowStep.progress
        )
        async with self.session_factory() as session:
            rows = await session.execute(
                select(WorkflowRun, Workflow.name, Project)
                .join(Workflow, Workflow.id == WorkflowRun.workflow_id)
                .join(Project, Project.id == Workflow.project_id)
                .where(
                    Project.user_id == user_id,
                    Project.kind != "inference",
                    or_(WorkflowRun.to_run.is_(None), WorkflowRun.to_run > 0),
                )
                .order_by(WorkflowRun.id.desc())
                .limit(limit)
                .options(steps)
            )
            return [tuple(row) for row in rows]

    async def clear_finished(
        self, workflow_id: str, statuses: tuple[str, ...] | None = None
    ) -> int:
        """Delete the finished runs of a workflow, or only those in ``statuses``, with their steps.

        A run that has not finished is kept: it is still being followed.
        """
        where = [WorkflowRun.workflow_id == workflow_id, WorkflowRun.status.not_in(ACTIVE_RUN)]
        if statuses is not None:
            where.append(WorkflowRun.status.in_(statuses))
        async with self.session_factory() as session:
            ids = select(WorkflowRun.id).where(*where)
            await session.execute(delete(WorkflowStep).where(WorkflowStep.run_id.in_(ids)))
            result = await session.execute(delete(WorkflowRun).where(*where))
            await session.commit()
            return result.rowcount or 0

    async def get_with_steps(self, run_id: str) -> WorkflowRun | None:
        async with self.session_factory() as session:
            result = await session.execute(
                select(WorkflowRun)
                .where(WorkflowRun.id == run_id)
                .options(selectinload(WorkflowRun.steps))
            )
            return result.scalar_one_or_none()

    async def expire_stale(self, workflow_id: str) -> None:
        """Fail runs whose worker must be gone: no task outlives the time limit.

        Without this, a run whose worker crashed would show as running forever
        and block the workflow.
        """
        cutoff = datetime.now(timezone.utc) - timedelta(
            seconds=settings.RUN_TIME_LIMIT + _STALE_GRACE_SECONDS
        )
        async with self.session_factory() as session:
            result = await session.execute(
                update(WorkflowRun)
                .where(
                    WorkflowRun.workflow_id == workflow_id,
                    WorkflowRun.status.in_(("running", "cancelling")),
                    WorkflowRun.updated_at < cutoff,
                )
                .values(status="failed", error="The worker stopped before the run finished")
            )
            if result.rowcount:
                await session.execute(
                    update(Node)
                    .where(Node.workflow_id == workflow_id, Node.status == "running")
                    .values(status="pending")
                )
            await session.commit()

    async def create_run(self, workflow_id: str, changed_node_ids: list[str]) -> WorkflowRun:
        """Create a pending run; raises ``RunInProgressError`` if one is still active.

        Two runs of a workflow would write the same artifacts and statuses.
        """
        async with self.session_factory() as session:
            await session.execute(_lock_workflow(workflow_id))
            active = await session.execute(
                select(WorkflowRun.id).where(
                    WorkflowRun.workflow_id == workflow_id,
                    WorkflowRun.status.in_(ACTIVE_RUN),
                )
            )
            active_id = active.scalars().first()
            if active_id is not None:
                raise RunInProgressError(active_id)
            nodes = await session.execute(select(Node).where(Node.workflow_id == workflow_id))
            run = WorkflowRun(
                workflow_id=workflow_id,
                status="pending",
                changed_node_ids=changed_node_ids,
                node_ids=sorted(flows_to_run(list(nodes.scalars()), changed_node_ids)),
            )
            session.add(run)
            await session.commit()
            await session.refresh(run)
            return run

    async def nodes_in_use(self, project_id: str) -> set[str]:
        """The nodes of a project that an active run is about."""
        async with self.session_factory() as session:
            rows = await session.execute(
                select(WorkflowRun.node_ids)
                .join(Workflow, Workflow.id == WorkflowRun.workflow_id)
                .where(Workflow.project_id == project_id, WorkflowRun.status.in_(ACTIVE_RUN))
            )
            return {node_id for (ids,) in rows for node_id in ids or []}

    async def running_in(self, *places) -> bool:
        """Whether a run is active in the workflows that match these conditions."""
        async with self.session_factory() as session:
            found = await session.execute(
                select(WorkflowRun.id)
                .join(Workflow, Workflow.id == WorkflowRun.workflow_id)
                .where(WorkflowRun.status.in_(ACTIVE_RUN), *places)
                .limit(1)
            )
            return found.first() is not None

    async def projects_running(self, project_ids: list[str], user_id: str) -> set[str]:
        """Those of these projects of the user that have an active run."""
        async with self.session_factory() as session:
            query = (
                select(Workflow.project_id)
                .join(WorkflowRun, Workflow.id == WorkflowRun.workflow_id)
                .join(Project, Project.id == Workflow.project_id)
                .where(
                    WorkflowRun.status.in_(ACTIVE_RUN),
                    Workflow.project_id.in_(project_ids),
                    Project.user_id == user_id,
                )
            )
            return set(await session.scalars(query))

    async def update_run_status(
        self, run_id: str, status: str, error: str = None, result: dict = None
    ):
        kwargs = {"status": status}
        if error is not None:
            kwargs["error"] = error
        if result is not None:
            kwargs["result"] = result
        await self.update(run_id, **kwargs)

    async def cancel(self, run_id: str) -> str | None:
        """Move a run one step towards ``cancelled``; None if it already finished.

        A pending run is cancelled outright.  A running one is asked to stop, and
        asking a second time releases it even if its worker no longer exists.
        """
        steps = (("pending", "cancelled"), ("cancelling", "cancelled"), ("running", "cancelling"))
        async with self.session_factory() as session:
            for source, target in steps:
                result = await session.execute(
                    update(WorkflowRun)
                    .where(WorkflowRun.id == run_id, WorkflowRun.status == source)
                    .values(
                        status=target,
                        **({"finished_at": _now()} if source == "cancelling" else {}),
                    )
                )
                if result.rowcount:
                    if source == "cancelling":
                        run = await session.get(WorkflowRun, run_id)
                        await session.execute(
                            update(Node)
                            .where(Node.workflow_id == run.workflow_id, Node.status == "running")
                            .values(status="pending")
                        )
                    await session.commit()
                    return target
        return None

    # ── Sync (Celery engine layer) ────────────────────────────────────

    # Every transition is a conditional UPDATE, so the worker and a user
    # cancelling at the same moment can never overwrite each other.

    @staticmethod
    def _sync_transition(run_id: str, sources: tuple[str, ...], status: str, **values) -> bool:
        from app.engine.repositories.db import get_sync_session

        with get_sync_session() as session:
            changed = (
                session.query(WorkflowRun)
                .filter(WorkflowRun.id == run_id, WorkflowRun.status.in_(sources))
                .update({"status": status, **values}, synchronize_session=False)
            )
            session.commit()
            return bool(changed)

    @staticmethod
    def sync_node_ids(run_id: str) -> set[str]:
        from app.engine.repositories.db import get_sync_session

        with get_sync_session() as session:
            return set(session.query(WorkflowRun.node_ids).filter_by(id=run_id).scalar() or [])

    @staticmethod
    def sync_set_to_run(run_id: str, count: int) -> None:
        from app.engine.repositories.db import get_sync_session

        with get_sync_session() as session:
            session.query(WorkflowRun).filter_by(id=run_id).update({"to_run": count})
            session.commit()

    @staticmethod
    def sync_start(run_id: str) -> bool:
        """Claim a run for execution; False if it was cancelled or has finished.

        ``running`` is claimable because a task lost with its worker is delivered
        again, ``failed`` because Celery retries the task — unless the user has
        started another run of the workflow in the meantime.
        """
        from app.engine.repositories.db import get_sync_session

        with get_sync_session() as session:
            run = session.get(WorkflowRun, run_id)
            if run is None:
                return False
            # The same lock as create_run, so neither can miss the other's run.
            session.execute(_lock_workflow(run.workflow_id))
            others = session.query(WorkflowRun.id).filter(
                WorkflowRun.workflow_id == run.workflow_id,
                WorkflowRun.id != run_id,
                WorkflowRun.status.in_(ACTIVE_RUN),
            )
            if others.first():
                return False
            changed = (
                session.query(WorkflowRun)
                .filter(
                    WorkflowRun.id == run_id,
                    WorkflowRun.status.in_(("pending", "running", "failed")),
                )
                .update(
                    {
                        "status": "running",
                        "error": None,
                        "started_at": _now(),
                        "finished_at": None,
                    },
                    synchronize_session=False,
                )
            )
            session.commit()
            return bool(changed)

    @staticmethod
    def sync_finish(
        run_id: str, status: str, error: str | None = None, result: dict | None = None
    ) -> str:
        """Record the outcome, unless the run was cancelled; returns the final status."""
        over = {"finished_at": _now()}
        if not WorkflowRunRepository._sync_transition(
            run_id, ("running",), status, error=error, result=result, **over
        ):
            WorkflowRunRepository._sync_transition(run_id, ("cancelling",), "cancelled", **over)
            status = "cancelled"
        try:
            WorkflowRunRepository._sync_forget_old(run_id)
        except Exception:  # the next run tries again
            logger.warning("Could not delete the old runs", exc_info=True)
        return status

    @staticmethod
    def _sync_forget_old(run_id: str) -> None:
        """Keep the last runs of the workflow of this one, with those that say why a node failed."""
        from app.engine.repositories.db import get_sync_session

        with get_sync_session() as session:
            workflow_id = session.query(WorkflowRun.workflow_id).filter_by(id=run_id).scalar()
            runs = session.query(WorkflowRun.id).filter_by(workflow_id=workflow_id)
            last = runs.order_by(WorkflowRun.id.desc()).offset(KEPT_RUNS - 1).limit(1).scalar()
            if last is None:
                return
            old = runs.filter(WorkflowRun.id < last, WorkflowRun.status.not_in(ACTIVE_RUN))
            going = {found for (found,) in old}
            if not going:
                return
            # The editor shows the reason until the node runs again, see ``latest_for_node``.
            nodes = session.query(Node.id).filter(
                Node.workflow_id == workflow_id, Node.status.in_(("failed", "skipped"))
            )
            for (node_id,) in nodes:
                steps = session.query(WorkflowStep.run_id).join(WorkflowRun)
                steps = steps.filter(
                    WorkflowRun.workflow_id == workflow_id, WorkflowStep.node_id == node_id
                )
                going.discard(steps.order_by(WorkflowStep.id.desc()).limit(1).scalar())
            ids = sorted(going)
            for start in range(0, len(ids), 500):  # a statement can only name so many
                some = ids[start : start + 500]
                for column in (WorkflowStep.run_id, WorkflowRun.id):
                    session.execute(delete(column.class_).where(column.in_(some)))
            session.commit()

    @staticmethod
    def sync_abandon(run_id: str, error: str) -> None:
        """End a run whose worker is gone; does nothing if it is already over."""
        from app.engine.repositories.db import get_sync_session

        with get_sync_session() as session:
            run = session.get(WorkflowRun, run_id)
            if run is None:
                return
            ended = 0
            for status, sources in (
                ("cancelled", ("cancelling",)),
                ("failed", ("pending", "running")),
            ):
                ended += (
                    session.query(WorkflowRun)
                    .filter(WorkflowRun.id == run_id, WorkflowRun.status.in_(sources))
                    .update(
                        {"status": status, "error": error if status == "failed" else None},
                        synchronize_session=False,
                    )
                )
            if ended:
                session.query(Node).filter_by(workflow_id=run.workflow_id, status="running").update(
                    {"status": "pending"}, synchronize_session=False
                )
            session.commit()

    @staticmethod
    def sync_abandon_all(error: str) -> None:
        """End every unfinished run — only for the local edition, where one server owns them."""
        from app.engine.repositories.db import get_sync_session

        with get_sync_session() as session:
            active = session.query(WorkflowRun.id).filter(WorkflowRun.status.in_(ACTIVE_RUN)).all()
        for (run_id,) in active:
            WorkflowRunRepository.sync_abandon(run_id, error)

    @staticmethod
    def sync_get_status(run_id: str) -> str | None:
        from app.engine.repositories.db import get_sync_session

        with get_sync_session() as session:
            return session.query(WorkflowRun.status).filter_by(id=run_id).scalar()

    @staticmethod
    def sync_is_cancelled(run_id: str) -> bool:
        return WorkflowRunRepository.sync_get_status(run_id) in ("cancelling", "cancelled")


class WorkflowStepRepository(BaseRepository[WorkflowStep]):
    model = WorkflowStep

    async def latest_for_node(self, node_id: str) -> WorkflowStep | None:
        async with self.session_factory() as session:
            result = await session.execute(
                select(WorkflowStep)
                .where(WorkflowStep.node_id == node_id)
                .order_by(WorkflowStep.id.desc())
                .limit(1)
            )
            return result.scalar_one_or_none()

    # ── Sync (Celery engine layer) ────────────────────────────────────

    @staticmethod
    def sync_create(run_id: str, node_id: str, node_type: str, starts: bool = False):
        """Create a pending workflow step synchronously; with ``starts``, its time runs."""
        from app.engine.repositories.db import get_sync_session

        try:
            with get_sync_session() as session:
                step = WorkflowStep(
                    run_id=run_id,
                    node_id=node_id,
                    node_type=node_type,
                    status="pending",
                    started_at=_now() if starts else None,
                )
                session.add(step)
                session.commit()
        except Exception:
            logger.exception("Failed to create step for node %s", node_id)

    @staticmethod
    def sync_progress(run_id: str, node_id: str, progress: dict) -> None:
        """How far a node is. Not worth failing it for."""
        from app.engine.repositories.db import get_sync_session

        try:
            with get_sync_session() as session:
                session.query(WorkflowStep).filter_by(
                    run_id=run_id, node_id=node_id, status="pending"
                ).update({"progress": progress}, synchronize_session=False)
                session.commit()
        except Exception:
            logger.warning("Failed to keep the progress of node %s", node_id, exc_info=True)

    @staticmethod
    def sync_update(run_id: str, node_id: str, status: str, error: str = None, result: dict = None):
        """Update the latest workflow step for a node in a run synchronously."""
        from app.engine.repositories.db import get_sync_session

        try:
            with get_sync_session() as session:
                step = (
                    session.query(WorkflowStep)
                    .filter_by(run_id=run_id, node_id=node_id)
                    .order_by(WorkflowStep.id.desc())
                    .first()
                )
                if step:
                    step.status = status
                    step.progress = None
                    if step.started_at:
                        step.finished_at = _now()
                    if error is not None:
                        step.error = error
                    if result is not None:
                        step.result = result
                    session.commit()
        except Exception:
            logger.exception("Failed to update step for node %s", node_id)
