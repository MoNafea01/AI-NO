"""Workflow executor — background execution with DAG-based ordering and status tracking.

The run itself is ``runner.py``: each node starts as soon as the nodes before it have finished.
The application says who carries it out (``submit_run``): a worker process on this computer,
or Celery on the server.
Uses hash-based execution caching to skip nodes whose inputs haven't changed.
"""

import logging
from collections.abc import Awaitable, Callable

from app.engine.dag import (  # noqa: F401 — re-exported for shared use
    build_dag,
    find_downstream,
    topological_sort,
)

logger = logging.getLogger(__name__)


class DispatchError(Exception):
    """The run could not be handed to a worker."""


class WorkflowExecutor:
    """Launches background workflow execution with status tracking."""

    async def run_workflow(
        self,
        workflow_id: str,
        project_id: str,
        changed_node_ids: list[str],
        db_client,
        submit: Callable[[dict], Awaitable[None]],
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
            await submit(job)
        except Exception as exc:
            logger.exception("Could not queue workflow run %s", run.id)
            await run_repo.update_run_status(
                run.id,
                "failed",
                error="The run could not be queued: no worker can be reached",
            )
            raise DispatchError from exc

        return run.id
