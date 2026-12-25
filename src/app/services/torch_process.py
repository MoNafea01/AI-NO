"""Work with networks for the server process, which an installed AI-NO keeps free of PyTorch.

PyTorch takes seconds to load and a lot of memory, and on Windows it cannot be replaced or
removed while a process uses it. So a process of its own loads it once, stays for the steps that
usually follow each other (creating a flow, trying it, publishing it), and then closes.
"""

import logging
import multiprocessing
import threading
import traceback
from multiprocessing.connection import wait

from app.engine import compute
from app.engine.exceptions import ConfigurationError, TorchMissingError

logger = logging.getLogger(__name__)

_STAYS = 5 * 60  # seconds without work
_AT_ONCE = 2  # the second one only starts while the first is busy


def _main(connection) -> None:
    from app.services.local_runner import prepare_process

    prepare_process()
    try:
        # What answers programs uses the processor too, and a training may need the whole GPU.
        compute.use_device("cpu")
        compute.need_torch()
        import app.services.inference.publish  # noqa: F401 - slow, so done before it is needed
    except Exception:
        logger.exception("The process for PyTorch could not prepare")  # the work says why
    connection.send("ready")
    while True:
        try:
            call, args, kwargs = connection.recv()
        except (EOFError, OSError):
            return
        try:
            done = (True, call(*args, **kwargs))
        except Exception as e:
            e.add_note(traceback.format_exc())
            done = (False, e)
        try:
            connection.send(done)
        except OSError:
            return
        except Exception as e:  # it cannot be sent
            logger.exception("The result of %s cannot be sent", call)
            connection.send((False, RuntimeError(str(e))))
        del done


class _Helper:
    def __init__(self):
        context = multiprocessing.get_context("spawn")
        self.connection, child = context.Pipe()
        self.process = context.Process(target=_main, args=(child,), name="aino-torch", daemon=True)
        self.process.start()
        child.close()
        self._is_ready = False

    def work(self, *what):
        if not self._is_ready:
            # On Windows the connection does not end with a process that is killed while it starts.
            if self.connection not in wait([self.connection, self.process.sentinel]):
                raise EOFError
            self.connection.recv()
            self._is_ready = True
        self.connection.send(what)
        return self.connection.recv()

    def kill(self) -> None:
        self.process.kill()
        self.process.join(5)
        self.connection.close()


class TorchProcesses:
    def __init__(self, stays: float = _STAYS):
        self._stays = stays
        self._lock = threading.Lock()
        self._places = threading.BoundedSemaphore(_AT_ONCE)
        self._idle: list[_Helper] = []
        self._busy: set[_Helper] = set()
        self._timer: threading.Timer | None = None

    def run(self, call, *args, **kwargs):
        with self._places:
            helper = self._take()
            try:
                worked, result = helper.work(call, args, kwargs)
            except (EOFError, OSError):
                self._drop(helper)
                raise ConfigurationError(
                    "The process that works with networks stopped unexpectedly. Try again"
                ) from None
            except BaseException:  # what it was given cannot be sent
                self._drop(helper)
                raise
            self._give_back(helper)
        if worked:
            return result
        raise result

    def warm_up(self) -> None:
        """Start one now, as it will be needed soon."""
        with self._lock:
            if compute.active_torch() and not self._idle and not self._busy:
                self._idle.append(_Helper())
                self._wait()

    def close(self, now: bool = False) -> None:
        """One at work finishes that first, unless it has to be ``now``."""
        with self._lock:
            closing = [*self._idle, *(self._busy if now else ())]
            self._idle, self._busy = [], set()
            if self._timer:
                self._timer.cancel()
        for helper in closing:
            helper.process.kill()  # who waits for a busy one hears that it is gone
            helper.process.join(5)

    def _take(self) -> _Helper:
        with self._lock:
            helper = None
            while self._idle and helper is None:
                helper = self._idle.pop()
                if not helper.process.is_alive():
                    helper.kill()
                    helper = None
            helper = helper or _Helper()
            self._busy.add(helper)
            return helper

    def _give_back(self, helper: _Helper) -> None:
        with self._lock:
            if stays := helper in self._busy:  # not closed meanwhile, as for another PyTorch
                self._busy.remove(helper)
                self._idle.append(helper)
                self._wait()
        if not stays:
            helper.kill()

    def _drop(self, helper: _Helper) -> None:
        with self._lock:
            self._busy.discard(helper)
        helper.kill()

    def _wait(self) -> None:
        if self._timer:
            self._timer.cancel()
        self._timer = threading.Timer(self._stays, self._rest)
        self._timer.daemon = True
        self._timer.start()

    def _rest(self) -> None:
        with self._lock:
            if threading.current_thread() is not self._timer:  # used again since
                return
            idle, self._idle = self._idle, []
        for helper in idle:
            helper.kill()


torch_processes = TorchProcesses()


def with_torch(call, *args, **kwargs):
    """``call(...)``, in another process if it turns out to need PyTorch."""
    try:
        return call(*args, **kwargs)
    except TorchMissingError:
        if not compute.active_torch():
            raise
    return torch_processes.run(call, *args, **kwargs)
