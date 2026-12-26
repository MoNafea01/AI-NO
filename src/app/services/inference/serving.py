"""The process that keeps published models in memory and answers with them.

It is apart from the server, which stays free of PyTorch, and from the worker, so a training does
not make a request wait.  There is one for all the endpoints, and none while nothing is running.
If it stops or hangs, it is started again.
"""

import asyncio
import itertools
import logging
import multiprocessing
import queue
import threading
import time
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor

from app.engine.exceptions import EngineError
from app.services.local_runner import prepare_process

logger = logging.getLogger(__name__)

TIME_LIMIT = 30  # seconds for a request
_AT_ONCE = 4  # requests, each for another model


class UnavailableError(Exception):
    """Why there is no answer now, for the program that asked."""


class WrongRequestError(Exception):
    """What is wrong with the rows."""


class StoppedError(Exception):
    """The endpoint was stopped."""


# ── In the process ────────────────────────────────────────────────────


def _open(version_id: str):
    from app.db.sql.models.inference_version import InferenceVersion
    from app.engine.repositories.db import get_sync_session

    from .versions import opened

    with get_sync_session() as session:
        version = session.get(InferenceVersion, version_id)
        if version is None:
            raise EngineError("The version was deleted")
        return version.number, opened(version)


def answer_in_process(connection) -> None:
    prepare_process()
    from app.engine.compute import use_device

    use_device("cpu")  # the GPU is for training
    _serve(connection, _open)


def _serve(connection, open_version: Callable) -> None:
    """``open_version(id)`` gives the number of a version and its ``Answerer``."""
    sending = threading.Lock()
    # version -> (number, Answerer, its thread). With one thread for each model, many requests for
    # one of them do not keep the others waiting.
    models: dict = {}
    answering = threading.BoundedSemaphore(_AT_ONCE)

    def send(*message) -> None:
        with sending:
            try:
                connection.send(message)
            except OSError:  # the server is gone
                pass

    def load(version_id: str) -> None:
        problem = None
        try:
            number, answerer = open_version(version_id)
            models[version_id] = (number, answerer, ThreadPoolExecutor(1))
        except EngineError as e:
            problem = str(e)
        except Exception:
            logger.exception("Could not load version %s", version_id)
            problem = "The model could not be loaded"
        send("loaded", version_id, problem)

    def answer(number: int, version: int, answerer, rows: list) -> None:
        try:
            with answering:
                predictions = answerer.respond(rows)
            send("answered", number, {"predictions": predictions, "version": version}, None)
        except EngineError as e:
            send("answered", number, None, str(e))
        except Exception:
            logger.exception("Could not answer")
            send("answered", number, None, "The model could not answer these rows")

    with ThreadPoolExecutor(1) as loading:
        while True:
            try:
                what, *values = connection.recv()
            except (EOFError, OSError):
                return
            if what == "load":
                loading.submit(load, *values)
            elif what == "drop":
                if model := models.pop(values[0], None):
                    model[2].shutdown(wait=False)  # after what it was already asked
            else:
                number, version_id, rows = values
                version, answerer, thread = models[version_id]
                thread.submit(answer, number, version, answerer, rows)


# ── In the server ─────────────────────────────────────────────────────


def _pass_on(outbox: queue.SimpleQueue, connection) -> None:
    """In a thread of its own: a process that hangs does not read, and must not stop the server."""
    try:
        while message := outbox.get():
            connection.send(message)
    except OSError:  # the process is gone, which the listener notices
        pass


class Serving:
    """Each flow answers with the version it was given last, once that is loaded."""

    def __init__(self, target: Callable = answer_in_process):
        self.target = target  # what the process does
        self._lock = threading.RLock()
        self._process = None
        self._outbox: queue.SimpleQueue = queue.SimpleQueue()
        self._open = False
        self._wanted: dict[str, str] = {}  # flow -> version
        self._using: dict[str, str] = {}  # flow -> version that is loaded
        self._loads: dict[str, Future] = {}  # version -> done, or why it cannot be loaded
        self._answers: dict[int, Future] = {}
        self._numbers = itertools.count()
        self._last_answer = 0.0

    def start(self, wanted: dict[str, str]) -> None:
        with self._lock:
            self._open, self._wanted = True, dict(wanted)
            self._begin()

    def stop(self) -> None:
        with self._lock:
            self._open = False
            self._end("AI-NO is closing")

    def restart(self) -> None:
        """Also with the PyTorch that is there now."""
        with self._lock:
            self._end("The model is loading. Try again in a moment")
            self._begin()

    def use(self, flow_id: str, version_id: str) -> None:
        with self._lock:
            self._wanted[flow_id] = version_id
            if self._process is None:
                self._begin()
            else:
                self._load(version_id)

    def forget(self, flow_id: str) -> None:
        with self._lock:
            self._using.pop(flow_id, None)
            if self._wanted.pop(flow_id, None) is None:
                return
            if self._wanted:
                self._tidy()
            else:
                self._end("The endpoint was stopped")

    def flows(self) -> list[str]:
        """Those that should answer."""
        with self._lock:
            return list(self._wanted)

    def state(self, flow_id: str) -> tuple[str, str | None]:
        """ "ready", "loading" or "failed" for the version it was given last, and why it failed."""
        with self._lock:
            load = self._loads.get(self._wanted.get(flow_id))
            if load is None or not load.done():
                return "loading", None
            return ("failed", str(load.exception())) if load.exception() else ("ready", None)

    async def answer(self, flow_id: str, rows: list) -> dict:
        until = time.monotonic() + TIME_LIMIT
        with self._lock:
            if flow_id not in self._wanted:
                raise StoppedError
            if self._process is None:
                self._begin()
            load = self._loads[self._using.get(flow_id) or self._wanted[flow_id]]
        try:
            await self._wait(load, until)
        except TimeoutError:
            raise UnavailableError("The model is loading. Try again in a moment") from None
        with self._lock:
            process, version_id = self._process, self._using.get(flow_id)
            if version_id is None:  # stopped since, or its process was
                raise UnavailableError("The model is loading. Try again in a moment")
            number, answer = next(self._numbers), Future()
            self._answers[number] = answer
            asked = time.monotonic()
            self._send("answer", number, version_id, rows)
        try:
            return await self._wait(answer, until)
        except TimeoutError:
            await asyncio.to_thread(self._gave_up, number, process, asked)
            raise UnavailableError(f"The model did not answer in {TIME_LIMIT} seconds") from None

    def _gave_up(self, number: int, process, asked: float) -> None:
        with self._lock:
            self._answers.pop(number, None)
            # It hangs, unless it was busy with the requests of others.
            if process is self._process and self._last_answer <= asked:
                logger.warning("The serving process did not answer, and is started again")
                self.restart()

    @staticmethod
    async def _wait(future: Future, until: float):
        # Shielded: others wait for the same model.
        waiting = asyncio.shield(asyncio.wrap_future(future))
        return await asyncio.wait_for(waiting, max(0.0, until - time.monotonic()))

    # ── With the lock held ──

    def _begin(self) -> None:
        if not self._open or not self._wanted:
            return
        context = multiprocessing.get_context("spawn")
        connection, child = context.Pipe()
        self._process = context.Process(
            target=self.target, args=(child,), name="aino-serving", daemon=True
        )
        self._process.start()
        child.close()
        self._outbox = queue.SimpleQueue()
        for work, of in ((self._listen, self._process), (_pass_on, self._outbox)):
            threading.Thread(target=work, args=(of, connection), daemon=True).start()
        for version_id in self._wanted.values():
            self._load(version_id)

    def _end(self, reason: str) -> None:
        process, self._process = self._process, None
        self._outbox.put(None)
        if process:
            process.kill()  # its listener closes the connection
            process.join(5)
        self._using = {}
        waiting = [f for f in (*self._loads.values(), *self._answers.values()) if not f.done()]
        self._loads, self._answers = {}, {}
        for future in waiting:
            future.set_exception(UnavailableError(reason))

    def _load(self, version_id: str) -> None:
        if version_id not in self._loads:
            self._loads[version_id] = Future()
            self._send("load", version_id)

    def _tidy(self) -> None:
        """Free the models that no flow uses any more."""
        used = {*self._wanted.values(), *self._using.values()}
        for version_id in [v for v, load in self._loads.items() if v not in used and load.done()]:
            del self._loads[version_id]
            self._send("drop", version_id)

    def _send(self, *message) -> None:
        self._outbox.put(message)

    # ── The listener's thread ──

    def _listen(self, process, connection) -> None:
        while True:
            try:
                what, *values = connection.recv()
            except (EOFError, OSError):
                break
            with self._lock:
                if process is self._process:
                    getattr(self, f"_{what}")(*values)
        connection.close()
        with self._lock:
            if process is self._process:
                logger.warning("The serving process stopped unexpectedly")
                worked = bool(self._using)
                self._end("The model stopped unexpectedly. Try again in a moment")
                if worked:  # otherwise at the next request, so it does not go round and round
                    self._begin()

    def _loaded(self, version_id: str, problem: str | None) -> None:
        load = self._loads[version_id]
        if problem:
            load.set_exception(UnavailableError(problem))
        else:
            for flow_id, wanted in self._wanted.items():
                if wanted == version_id:
                    self._using[flow_id] = version_id
            load.set_result(None)
        self._tidy()

    def _answered(self, number: int, answer: dict | None, problem: str | None) -> None:
        self._last_answer = time.monotonic()
        if future := self._answers.pop(number, None):
            if problem:
                future.set_exception(WrongRequestError(problem))
            else:
                future.set_result(answer)


serving = Serving()
