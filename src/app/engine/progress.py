"""How far the node that runs in this thread is, for whoever watches the run."""

import time

from .cancellation import current_node


def progress_report(interval: float = 1.0):
    """A function to call after every part of a long job, with ``done`` and ``total`` and more.

    Only what is said once in ``interval`` seconds is kept, in the step of the node.
    """
    from app.db.sql.repositories.workflow import WorkflowStepRepository

    run_id, node_id = current_node()
    next_report = time.monotonic() + interval  # what is over by then needs no report

    def report(**progress) -> None:
        nonlocal next_report
        if node_id is not None and time.monotonic() >= next_report:
            WorkflowStepRepository.sync_progress(run_id, node_id, progress)
            next_report = time.monotonic() + interval

    return report
