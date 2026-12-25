"""The process that works with networks for a server without PyTorch."""

import os
import sys
import threading
import time

import pytest

from app.engine.exceptions import ConfigurationError, ValidationError
from app.services.torch_process import TorchProcesses


# What the process is asked to do. It finds them by the name of this module.
def _who() -> int:
    return os.getpid()


def _knows_torch() -> bool:
    return "torch" in sys.modules and "app.services.inference.publish" in sys.modules


def _wait_and_say(seconds: float) -> int:
    time.sleep(seconds)
    return os.getpid()


def _refuse() -> None:
    raise ValidationError(["Not like this"])


def _crash() -> None:
    os._exit(1)


def _unsendable():
    return threading.Lock()


@pytest.fixture
def active(tmp_path, monkeypatch):
    monkeypatch.setenv("AINO_TORCH_DIR", str(tmp_path))
    (tmp_path / "cpu-1").mkdir()
    (tmp_path / "active.txt").write_text("cpu-1")


@pytest.fixture
def processes(active):
    made = TorchProcesses()
    yield made
    made.close(now=True)


def test_it_stays_and_says_what_went_wrong(processes):
    first = processes.run(_who)
    assert first != os.getpid() and processes.run(_knows_torch)
    with pytest.raises(ValidationError, match="Not like this"):
        processes.run(_refuse)
    with pytest.raises(RuntimeError):
        processes.run(_unsendable)
    assert processes.run(_who) == first

    with pytest.raises(ConfigurationError, match="Try again"):
        processes.run(_crash)
    second = processes.run(_who)
    assert second != first
    processes._idle[0].process.kill()  # somebody else did, while it had nothing to do
    processes._idle[0].process.join()
    assert processes.run(_who) not in (first, second)


def test_it_closes_when_it_is_not_needed(active):
    processes = TorchProcesses(stays=0.3)
    processes.run(_who)
    [helper] = processes._idle
    # Not with ``join``: on Linux only one thread hears that a process ended, and that is the timer's.
    end = time.monotonic() + 10
    while not helper.connection.closed and time.monotonic() < end:
        time.sleep(0.02)
    assert helper.connection.closed and not helper.process.is_alive() and not processes._idle


def test_closing_while_it_works(processes):
    processes.warm_up()
    processes.warm_up()
    [helper] = processes._idle
    answers = []

    def ask():
        try:
            answers.append(processes.run(_wait_and_say, 1))
        except ConfigurationError as e:
            answers.append(e)

    def start():
        thread = threading.Thread(target=ask)
        thread.start()
        while not processes._busy:
            time.sleep(0.01)
        return thread

    # Another PyTorch was chosen: what it does now is finished, and the next one is new.
    thread = start()
    processes.close()
    thread.join(60)
    assert answers == [helper.process.pid] and not processes._idle
    assert not helper.process.is_alive()

    thread = start()
    processes.close(now=True)
    thread.join(20)
    assert isinstance(answers[1], ConfigurationError)


def test_none_is_started_without_an_installed_pytorch(monkeypatch):
    monkeypatch.delenv("AINO_TORCH_DIR", raising=False)
    processes = TorchProcesses()
    processes.warm_up()
    assert not processes._idle
