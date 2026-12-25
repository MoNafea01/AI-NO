"""Runs workflows on this computer, without a broker — the local edition's Celery.

Each worker is a separate process, so training never freezes the server, a crash
in native code cannot take it down, and a stuck run can be killed.  A thread per
worker hands it one run at a time and watches over it.  The database is the only
record of runs; the queue itself lives in memory.
"""

import logging
import multiprocessing
import os
import queue
import signal
import sys
import threading
import time

from app.core.config import settings

logger = logging.getLogger(__name__)

_POLL_SECONDS = 0.25
_LOG_LIMIT = 5_000_000  # bytes
# How long a run may keep computing after the user released it with a second cancel.
_RELEASED_GRACE_SECONDS = 2
_TIME_LIMIT_GRACE_SECONDS = 5


def log_to_file(folder: str) -> None:
    """Without a console, as when started from the Start menu, messages go to ``aino.log``."""
    if sys.stdout is None or sys.stderr is None:
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, "aino.log")
        try:
            if os.path.getsize(path) > _LOG_LIMIT:
                os.replace(path, f"{path}.old")
        except OSError:  # there is none yet, or another process is writing to it
            pass
        sys.stdout = sys.stderr = open(path, "a", encoding="utf-8", errors="replace", buffering=1)


def _exit_with_server() -> None:
    multiprocessing.parent_process().join()
    os._exit(1)


def prepare_process() -> None:
    """The start of a process that works for the server for as long as that is open."""
    log_to_file(settings.local_data_dir)
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # Ctrl+C is the server's to handle

    # If the server is killed, stop at once, even in the middle of a training.
    threading.Thread(target=_exit_with_server, daemon=True).start()

    from app.core.logging import configure_logging

    configure_logging()
    from app.engine.compute import add_torch

    add_torch()


def _worker_main(connection) -> None:
    """Body of a worker process."""
    prepare_process()
    import app.services.node_service  # noqa: F401 — slow, so done before the first run arrives
    from app.engine.runner import run_workflow_job

    while True:
        try:
            job = connection.recv()
        except (EOFError, OSError):
            return  # the server is gone
        try:
            run_workflow_job(**job)
        except Exception:
            logger.exception("Workflow run %s failed", job["run_id"])
        try:
            connection.send("done")
        except OSError:
            return


class _Worker:
    def __init__(self):
        # Spawned, not forked: a used GPU does not survive a fork.
        context = multiprocessing.get_context("spawn")
        self.connection, child = context.Pipe()
        self.process = context.Process(
            target=_worker_main, args=(child,), name="aino-worker", daemon=True
        )
        self.process.start()
        child.close()

    def kill(self) -> None:
        self.process.kill()
        self.process.join(5)
        self.connection.close()


class _DirectoryLock:
    """Keeps a second server off the same data; released even if this one crashes."""

    def __init__(self, path: str):
        self._file = open(path, "a+b")
        try:
            self._file.seek(0)
            if os.name == "nt":
                import msvcrt

                # Waits up to 10 seconds, for a copy that was closed just before this start.
                msvcrt.locking(self._file.fileno(), msvcrt.LK_LOCK, 1)
            else:
                import fcntl

                fcntl.flock(self._file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self._file.close()
            raise RuntimeError("AI-NO is already running with this data directory") from None

    def release(self) -> None:
        self._file.close()


class LocalRunner:
    def __init__(self):
        self._jobs: queue.Queue = queue.Queue()
        self._stopping = threading.Event()
        self._threads: list[threading.Thread] = []
        self._lock: _DirectoryLock | None = None
        self._generation = 0

    def start(self) -> None:
        from app.db.sql.repositories.workflow import WorkflowRunRepository

        self._lock = _DirectoryLock(os.path.join(settings.local_data_dir, ".lock"))
        # The queue died with the previous server, so nobody is working on these.
        WorkflowRunRepository.sync_abandon_all("AI-NO was closed before the run finished")
        self._jobs = queue.Queue()
        self._stopping.clear()
        self._threads = [
            threading.Thread(target=self._supervise, name=f"aino-supervisor-{i}", daemon=True)
            for i in range(settings.LOCAL_WORKERS)
        ]
        for thread in self._threads:
            thread.start()

    def stop(self) -> None:
        from app.db.sql.repositories.workflow import WorkflowRunRepository

        if not self._threads:
            return
        self._stopping.set()
        for thread in self._threads:
            thread.join(10)
        self._threads = []
        WorkflowRunRepository.sync_abandon_all("AI-NO was closed before the run finished")
        if self._lock:
            self._lock.release()

    def submit(self, **job) -> None:
        if not self._threads or self._stopping.is_set():
            raise RuntimeError("The local runner is not running")
        self._jobs.put(job)

    def is_busy(self) -> bool:
        return self._jobs.unfinished_tasks > 0

    def renew_workers(self) -> None:
        """Replace each worker process once it is idle."""
        self._generation += 1

    # ── Supervisor thread ─────────────────────────────────────────────

    def _supervise(self) -> None:
        generation, worker = self._generation, _Worker()
        try:
            while not self._stopping.is_set():
                if generation != self._generation:
                    generation = self._generation
                    worker.kill()
                    worker = _Worker()
                try:
                    job = self._jobs.get(timeout=_POLL_SECONDS)
                except queue.Empty:
                    continue
                try:
                    if not worker.process.is_alive():
                        worker.kill()
                        worker = _Worker()
                    problem = self._execute(worker, job)
                    if problem:
                        worker.kill()
                        self._abandon(job["run_id"], problem)
                        if not self._stopping.is_set():
                            worker = _Worker()
                except Exception:
                    logger.exception("Could not supervise run %s", job["run_id"])
                    self._abandon(job["run_id"], "The run could not be started")
                finally:
                    self._jobs.task_done()
        finally:
            worker.kill()

    def _execute(self, worker: _Worker, job: dict) -> str | None:
        """Wait for a run; returns why its worker has to be replaced, if it has to."""
        from app.db.sql.repositories.workflow import WorkflowRunRepository

        try:
            worker.connection.send(job)
        except OSError:
            return "The worker process stopped unexpectedly"
        limit = settings.RUN_TIME_LIMIT
        deadline = time.monotonic() + limit + _TIME_LIMIT_GRACE_SECONDS
        released_at = None
        while True:
            try:
                if worker.connection.poll(_POLL_SECONDS):
                    worker.connection.recv()
                    return None
            except (EOFError, OSError):
                return "The worker process stopped unexpectedly"
            now = time.monotonic()
            if self._stopping.is_set():
                return "AI-NO was closed before the run finished"
            if now > deadline:
                return f"The run exceeded the time limit of {limit} seconds"
            # A run that is over while its worker is still busy has been released by
            # the user, or has timed out; free the worker for the next run.
            if WorkflowRunRepository.sync_get_status(job["run_id"]) in ("cancelled", "failed"):
                released_at = released_at or now
                if now - released_at > _RELEASED_GRACE_SECONDS:
                    return "The run was stopped"

    @staticmethod
    def _abandon(run_id: str, reason: str) -> None:
        from app.db.sql.repositories.workflow import WorkflowRunRepository

        try:
            WorkflowRunRepository.sync_abandon(run_id, reason)
        except Exception:
            logger.exception("Could not record the end of run %s", run_id)


local_runner = LocalRunner()
