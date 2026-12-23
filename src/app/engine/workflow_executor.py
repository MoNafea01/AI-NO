"""Workflow executor — background execution with DAG-based ordering and status tracking.

The run itself is ``runner.py``: each node starts as soon as the nodes before it have finished.
Dispatches to the Celery ``workflow_queue`` (so runs appear in Flower), or in the
local edition to a worker process on this computer.
Uses hash-based execution caching to skip nodes whose inputs haven't changed.
"""

import asyncio
import logging

from app.core.config import settings
from app.engine.dag import (  # noqa: F401 — re-exported for shared use
    build_dag,
    find_downstream,
    topological_sort,
)

logger = logging.getLogger(__name__)


class DispatchError(Exception):
    """The run could not be handed to a worker."""


class WorkflowExecutor:
    """Launches background workflow execution via Celery with status tracking."""

    async def run_workflow(
        self,
        workflow_id: str,
        project_id: str,
        changed_node_ids: list[str],
        db_client,
    ) -> str:
        """Create a WorkflowRun record and hand it to a worker.

        Returns the run_id immediately.  Poll ``GET /v1/workflows/runs/{run_id}``
        for status.  Raises ``RunInProgressError`` if the workflow is already running.
        """
        from app.db.sql.repositories.workflow import WorkflowRunRepository

        run_repo = WorkflowRunRepository(db_client)
        await run_repo.expire_stale(workflow_id)
        run = await run_repo.create_run(workflow_id, changed_node_ids)

        job = dict(
            run_id=run.id,
            project_id=project_id,
            workflow_id=workflow_id,
            changed_node_ids=changed_node_ids,
        )
        try:
            if settings.is_local:
                from app.services.local_runner import local_runner

                local_runner.submit(**job)
            else:
                from app.tasks.workflow import execute_workflow

                # In a thread and without retries: publishing blocks, and while the
                # broker is down it would otherwise freeze every other request.
                await asyncio.to_thread(execute_workflow.apply_async, kwargs=job, retry=False)
        except Exception as exc:
            logger.exception("Could not queue workflow run %s", run.id)
            await run_repo.update_run_status(
                run.id,
                "failed",
                error="The run could not be queued: no worker can be reached",
            )
            raise DispatchError from exc

        return run.id
