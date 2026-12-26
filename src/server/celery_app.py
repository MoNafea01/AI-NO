"""Celery application configuration for AI-NO."""

from celery import Celery
from celery.signals import worker_init, worker_ready

from app.core.config import settings

# Create Celery application
celery_app = Celery(
    "aino",
    broker=settings.CELERY_BROKER_URL,
    backend=settings.CELERY_RESULT_BACKEND,
    include=[
        "server.tasks",
    ],
)

# Configure Celery
celery_app.conf.update(
    task_serializer=settings.CELERY_TASK_SERIALIZER,
    result_serializer=settings.CELERY_RESULT_SERIALIZER,
    accept_content=settings.CELERY_ACCEPT_CONTENT,
    task_acks_late=settings.CELERY_ACKS_LATE,
    task_time_limit=settings.RUN_TIME_LIMIT,
    # Run and node status live in the database; nothing reads Celery's own results,
    # and storing them would make every dispatch depend on Redis being up.
    task_ignore_result=True,
    worker_concurrency=settings.CELERY_WORKER_CONCURRENCY,
    # A worker takes only the runs it can start now. More would wait behind long ones while
    # another worker is free, and RabbitMQ gives back what is not acknowledged for 30 minutes.
    worker_prefetch_multiplier=1,
    broker_connection_retry_on_startup=True,
    broker_connection_retry=True,
    broker_connection_max_retries=10,
    worker_cancel_long_running_tasks_on_connection_loss=True,
    task_routes={
        "server.tasks.execute_workflow": {"queue": "workflow_queue"},
    },
    timezone="UTC",
)

celery_app.conf.default_queue = "default"


@worker_init.connect
def _load_engine(**_kwargs) -> None:
    """Load PyTorch once, before the worker processes are forked."""
    import app.services.node_service  # noqa: F401


@worker_ready.connect
def _record_gpu(**_kwargs) -> None:
    from .compute import start_recording

    start_recording()
