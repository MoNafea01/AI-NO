"""Celery entry point for workflow runs."""

from app.engine.runner import run_workflow_job

from .celery_app import celery_app


@celery_app.task(
    bind=True,
    name="server.tasks.execute_workflow",
    max_retries=3,
    default_retry_delay=5,
)
def execute_workflow(
    self, run_id: str, project_id: str, workflow_id: str, changed_node_ids: list[str]
) -> dict:
    try:
        return run_workflow_job(run_id, project_id, workflow_id, changed_node_ids)
    except Exception as exc:
        try:
            self.retry(exc=exc)
        except Exception as retry_exc:
            return {"status": "failed", "error": str(retry_exc), "run_id": run_id}
