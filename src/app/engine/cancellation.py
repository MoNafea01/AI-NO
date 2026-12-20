"""Cooperative cancellation of workflow runs.

A worker thread cannot be killed safely, so running code asks whether its run
was cancelled (or ran out of time): between nodes, and between batches while training a network.  A
single scikit-learn ``fit`` offers no such hook and always finishes first.
"""

import time
from contextvars import ContextVar

_current_run: ContextVar[int | None] = ContextVar("current_run", default=None)


class RunCancelled(BaseException):
    """The run is over: the user cancelled it, or it exceeded its time limit.

    Derives from ``BaseException`` (like ``asyncio.CancelledError``) so the
    engine's broad ``except Exception`` handlers don't report it as a failure.
    """


def enter_run(run_id: str) -> None:
    """Associate this thread with a run."""
    _current_run.set(run_id)


def raise_if_cancelled() -> None:
    from app.db.sql.repositories.workflow import WorkflowRunRepository

    run_id = _current_run.get()
    if run_id is not None and WorkflowRunRepository.sync_get_status(run_id) != "running":
        raise RunCancelled(run_id)


def raise_if_run_over() -> None:
    """Stop before saving a result if the run no longer exists as far as users can tell.

    A node can outlive its run: one that timed out, or that was released by a second
    cancel.  Another run may own the workflow's nodes and files by then.  A run that is
    merely ``cancelling`` still keeps the node that just finished.
    """
    from app.db.sql.repositories.workflow import WorkflowRunRepository

    run_id = _current_run.get()
    if run_id is not None:
        if WorkflowRunRepository.sync_get_status(run_id) not in ("running", "cancelling"):
            raise RunCancelled(run_id)


def training_callback(interval: float = 1.0):
    """Keras callback that stops training soon after the run is cancelled."""
    from tensorflow.keras.callbacks import Callback

    class _StopOnCancel(Callback):
        def __init__(self):
            super().__init__()
            self._next_check = 0.0

        def on_train_batch_end(self, batch, logs=None):
            if time.monotonic() >= self._next_check:
                raise_if_cancelled()
                self._next_check = time.monotonic() + interval

    return _StopOnCancel()
