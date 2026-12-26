"""The serving process as the server sees it, with models that are made up."""

import asyncio
import os
import time

import pytest

from app.engine.exceptions import ValidationError
from app.services.inference import serving as module
from app.services.inference.serving import (
    Serving,
    StoppedError,
    UnavailableError,
    WrongRequestError,
)


class _Model:
    def __init__(self, name):
        self.name = name

    def respond(self, rows):
        if rows == ["crash"]:
            os._exit(3)
        if rows == ["wrong"]:
            raise ValidationError(["Row 1: a must be a number"])
        if rows[0] == "sleep":
            time.sleep(rows[1])
        return [{"value": f"{self.name} {os.getpid()}"}]


def _open(version):
    if version.startswith("slow"):
        time.sleep(1.5)
    if version == "broken":
        raise ValidationError(["The file is damaged"])
    if version == "deadly":
        os._exit(3)
    return int(version[-1]), _Model(version)


def _process(connection):
    module._serve(connection, _open)


@pytest.fixture
def serving():
    serving = Serving(_process)
    yield serving
    serving.stop()


async def _said(serving, flow="a"):
    """The version and the process that answer."""
    answer = await serving.answer(flow, ["row"])
    name, process = answer["predictions"][0]["value"].split()
    assert name.endswith(str(answer["version"]))
    return name, process


async def test_the_new_version_answers_once_it_is_loaded(serving):
    serving.start({"a": "v1", "b": "other7"})
    first, process = await _said(serving)
    assert first == "v1" and await _said(serving, "b") == ("other7", process)
    serving.use("a", "slow2")
    assert (await _said(serving))[0] == "v1" and serving.state("a") == ("loading", None)
    await asyncio.sleep(2)
    assert await _said(serving) == ("slow2", process) and serving.state("a") == ("ready", None)
    # One that cannot be loaded leaves the one before in place.
    serving.use("a", "broken")
    await asyncio.sleep(0.5)
    assert (await _said(serving))[0] == "slow2"
    assert serving.state("a") == ("failed", "The file is damaged")
    assert set(serving._loads) == {"slow2", "broken", "other7"}  # v1 is out of memory


async def test_problems_are_told_apart(serving):
    serving.start({"a": "broken", "b": "v1"})
    with pytest.raises(UnavailableError, match="damaged"):
        await serving.answer("a", ["row"])
    with pytest.raises(WrongRequestError, match="a must be a number"):
        await serving.answer("b", ["wrong"])
    with pytest.raises(StoppedError):
        await serving.answer("c", ["row"])


async def test_it_is_started_again_after_a_crash(serving):
    serving.start({"a": "v1"})
    _, before = await _said(serving)
    with pytest.raises(UnavailableError, match="stopped unexpectedly"):
        await serving.answer("a", ["crash"])
    name, after = await _said(serving)
    assert name == "v1" and after != before


async def test_a_model_that_ends_the_process_is_not_loaded_over_and_over(serving):
    serving.start({"a": "deadly"})
    for _ in range(2):  # it tries again when it is asked
        with pytest.raises(UnavailableError, match="stopped unexpectedly"):
            await serving.answer("a", ["row"])
        assert serving._process is None


async def test_one_that_hangs_is_started_again_and_a_slow_one_is_not(serving, monkeypatch):
    serving.start({"a": "v1", "b": "v2"})
    _, before = await _said(serving)
    monkeypatch.setattr(module, "TIME_LIMIT", 1)

    async def too_slow(flow):
        with pytest.raises(UnavailableError, match="did not answer in 1 seconds"):
            await serving.answer(flow, ["sleep", 5])

    async def others():
        await asyncio.sleep(0.5)
        await _said(serving, "b")

    await asyncio.gather(too_slow("a"), others())
    assert (await _said(serving, "b"))[1] == before
    await too_slow("b")
    monkeypatch.setattr(module, "TIME_LIMIT", 30)
    assert (await _said(serving, "a"))[1] != before


async def test_there_is_no_process_without_an_endpoint(serving):
    serving.start({})
    assert serving._process is None
    serving.use("a", "v1")
    serving.use("b", "v2")
    await _said(serving), await _said(serving, "b")
    process = serving._process
    serving.forget("a")
    assert process.is_alive() and set(serving._loads) == {"v2"}
    serving.forget("b")
    assert not process.is_alive() and serving._process is None
    serving.use("a", "v1")
    await _said(serving)
    serving.stop()
    assert serving._process is None


async def test_many_requests_for_one_model_do_not_keep_another_waiting(serving):
    serving.start({"a": "v1", "b": "other7"})
    await _said(serving)
    await _said(serving, "b")
    slow = [asyncio.create_task(serving.answer("a", ["sleep", 0.5])) for _ in range(8)]
    await asyncio.sleep(0.1)
    began = time.monotonic()
    await _said(serving, "b")
    assert time.monotonic() - began < 0.4
    await asyncio.gather(*slow)
