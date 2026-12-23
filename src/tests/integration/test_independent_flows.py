"""Separate flows of one workflow run side by side, without waiting for each other.

Overlaps are proven with events and barriers: a node that must run next to another one
waits for it, and gives up after ``PATIENCE`` seconds.
"""

import asyncio
import threading

import numpy as np
import pytest

from app.core.config import settings
from app.engine import runner

PATIENCE = 30


@pytest.fixture(autouse=True)
def four_at_a_time(monkeypatch):
    """Whatever the number of cores of this computer."""
    monkeypatch.setattr(runner, "MAX_NODES", 4)


@pytest.fixture
def before_node(monkeypatch):
    """Call ``hook(node_id)`` in the node's own thread, before the node does its work."""
    from app.services.node_service import NodeService

    original = NodeService.execute_node

    def install(hook):
        def execute(node_type, data):
            hook(data["node_id"])
            return original(node_type, data)

        monkeypatch.setattr(NodeService, "execute_node", staticmethod(execute))

    return install


async def _model_flow(flow, name, before_fit=0):
    """load → scaler… → fit, with ``before_fit`` scalers on the way of X."""
    await flow.add(f"{name}_load", "data_loader", params={"dataset_name": "iris"})
    await flow.add(f"{name}_model", "decision_tree_classifier")
    await flow.add(f"{name}_fit", "model_fitter")
    source = (f"{name}_load", "X")
    for i in range(before_fit):
        await flow.add(f"{name}_scaler{i}", "standard_scaler")
        await flow.add(f"{name}_scale{i}", "fit_transform_preprocessor")
        await flow.wire(
            (f"{name}_scaler{i}", "preprocessor", f"{name}_scale{i}", "Fitted Preprocessor"),
            (*source, f"{name}_scale{i}", "Data"),
        )
        source = (f"{name}_scale{i}", "transformed_data")
    await flow.wire(
        (*source, f"{name}_fit", "X"),
        (f"{name}_load", "y", f"{name}_fit", "y"),
        (f"{name}_model", "model", f"{name}_fit", "Model"),
    )


async def _network_flow(flow, name, **fit):
    await flow.add(f"{name}_load", "data_loader", params={"dataset_name": "iris"})
    await flow.add(f"{name}_input", "input_layer", params={"shape": [4]})
    await flow.add(f"{name}_drop", "dropout_layer", params={"rate": 0.3})
    await flow.add(f"{name}_d", "dense_layer", params={"units": 3, "activation": "softmax"})
    await flow.add(f"{name}_net", "sequential_model")
    await flow.add(
        f"{name}_compile", "model_compiler", params={"loss": "sparse_categorical_crossentropy"}
    )
    await flow.add(f"{name}_fit", "nn_fitter", params={"epochs": 2, **fit})
    await flow.wire(
        (f"{name}_input", "layer", f"{name}_drop", "layer"),
        (f"{name}_drop", "layer", f"{name}_d", "layer"),
        (f"{name}_d", "layer", f"{name}_net", "layer"),
        (f"{name}_net", "model", f"{name}_compile", "model"),
        (f"{name}_compile", "compiled_model", f"{name}_fit", "model"),
        (f"{name}_load", "X", f"{name}_fit", "X"),
        (f"{name}_load", "y", f"{name}_fit", "y"),
    )


async def test_a_short_flow_does_not_delay_a_long_one(make_flow, before_node):
    flow = await make_flow()
    await _model_flow(flow, "short")
    await _model_flow(flow, "long", before_fit=3)
    fits = {flow.ids["short_fit"], flow.ids["long_fit"]}
    both_training = threading.Barrier(2)

    def hook(node_id):
        if node_id in fits:
            both_training.wait(PATIENCE)  # breaks, and fails the node, unless they overlap

    before_node(hook)
    status, steps = await flow.run()
    assert status == "completed", steps
    assert set(steps) == set(flow.ids)


async def test_a_network_trains_next_to_a_model_of_another_flow(make_flow, before_node):
    flow = await make_flow()
    await _model_flow(flow, "tree")
    await _network_flow(flow, "nn")
    fits = {flow.ids["tree_fit"], flow.ids["nn_fit"]}
    both_training = threading.Barrier(2)
    before_node(lambda node_id: node_id in fits and both_training.wait(PATIENCE))
    status, steps = await flow.run()
    assert status == "completed", steps


async def test_branches_of_one_flow_do_not_wait_for_each_other(make_flow, before_node):
    flow = await make_flow()
    await _model_flow(flow, "a", before_fit=2)
    await flow.add("side", "standard_scaler")
    await flow.add("side_fit", "fit_transform_preprocessor")
    await flow.wire(
        ("side", "preprocessor", "side_fit", "Fitted Preprocessor"),
        ("a_load", "X", "side_fit", "Data"),
    )
    fit_started = threading.Event()

    def hook(node_id):
        if node_id == flow.ids["a_fit"]:
            fit_started.set()
        if node_id == flow.ids["side_fit"]:
            assert fit_started.wait(PATIENCE)

    before_node(hook)
    status, steps = await flow.run()
    assert status == "completed", steps


async def test_one_flow_fails_and_the_other_completes(make_flow, before_node):
    flow = await make_flow()
    await _model_flow(flow, "bad", before_fit=1)
    await _model_flow(flow, "good", before_fit=2)
    failed = threading.Event()

    def hook(node_id):
        if node_id == flow.ids["bad_scale0"]:
            failed.set()
            raise ValueError("broken on purpose")
        if node_id == flow.ids["good_scale0"]:
            assert failed.wait(PATIENCE)  # the other flow goes on after the failure

    before_node(hook)
    status, steps = await flow.run()
    assert status == "completed_with_errors"
    assert steps["bad_scale0"][0] == "failed" and "broken on purpose" in steps["bad_scale0"][1]
    reason = "Skipped: upstream did not complete: Fit Transform Preprocessor"
    assert steps["bad_fit"] == ("skipped", reason)
    assert {s for k, (s, _) in steps.items() if k.startswith("good")} == {"completed"}


async def test_a_skipped_node_names_everything_it_missed(make_flow, before_node):
    """It is looked at when both nodes before it have finished, not after the first failure."""
    flow = await make_flow()
    await flow.add("load", "data_loader", params={"dataset_name": "iris"}, displayed_name="Data")
    await flow.add("model", "decision_tree_classifier", displayed_name="Tree")
    await flow.add("fit", "model_fitter")
    await flow.wire(
        ("load", "X", "fit", "X"), ("load", "y", "fit", "y"), ("model", "model", "fit", "Model")
    )

    def hook(node_id):
        raise ValueError("broken on purpose")

    before_node(hook)
    _, steps = await flow.run()
    assert steps["fit"][0] == "skipped"
    assert "Data" in steps["fit"][1] and "Tree" in steps["fit"][1]


async def test_cancel_while_two_flows_run(make_flow, before_node):
    flow = await make_flow()
    await _model_flow(flow, "a", before_fit=1)
    await _model_flow(flow, "b", before_fit=1)
    loads = {flow.ids["a_load"], flow.ids["b_load"]}
    both_running, cancelled = threading.Barrier(3), threading.Event()
    seen = []

    def hook(node_id):
        seen.append(node_id)
        if node_id in loads:
            both_running.wait(PATIENCE)
            assert cancelled.wait(PATIENCE)

    before_node(hook)
    args = await flow.start()
    task = asyncio.create_task(flow.execute(args))
    await asyncio.to_thread(both_running.wait, PATIENCE)
    r = await flow.c.post(f"/api/v1/workflows/runs/{args['run_id']}/cancel", headers=flow.h)
    assert r.json()["status"] == "cancelling"
    cancelled.set()
    await asyncio.wait_for(task, PATIENCE)

    status, steps = await flow.status(args["run_id"])
    assert status == "cancelled"
    after = {f"{n}_{k}" for n in "ab" for k in ("scale0", "fit")}
    assert not after & set(steps)
    assert not {flow.ids[k] for k in after} & set(seen)
    for key in after:
        assert (await flow.get(key))["status"] == "pending"


async def test_time_limit_while_two_flows_run(make_flow, before_node, monkeypatch):
    flow = await make_flow()
    await _model_flow(flow, "a", before_fit=1)
    await _model_flow(flow, "b", before_fit=1)
    slow = {flow.ids["a_scale0"], flow.ids["b_scale0"]}
    both_running, timed_out = threading.Barrier(2), threading.Event()
    original = runner._time_out

    def time_out(*args):
        result = original(*args)
        timed_out.set()  # only now may the two nodes go on: their run is over
        return result

    def hook(node_id):
        if node_id in slow:
            both_running.wait(PATIENCE)
            assert timed_out.wait(PATIENCE)

    monkeypatch.setattr(runner, "_time_out", time_out)
    monkeypatch.setattr(settings, "CELERY_TASK_TIME_LIMIT", 10)
    before_node(hook)
    status, steps = await flow.run()
    assert status == "failed"
    for name in "ab":
        assert steps[f"{name}_scale0"] == (
            "failed",
            "The run exceeded the time limit of 10 seconds",
        )
        assert (await flow.get(f"{name}_scale0"))["status"] == "failed"
        assert f"{name}_fit" not in steps
        assert (await flow.get(f"{name}_fit"))["status"] == "pending"


async def test_a_cycle_is_skipped_and_the_rest_completes(make_flow):
    flow = await make_flow()
    await _model_flow(flow, "ok")
    for key in ("one", "two", "after"):
        await flow.add(key, "fit_transform_preprocessor", displayed_name=key.title())
    await flow.wire(
        ("two", "transformed_data", "one", "Data"),
        ("one", "transformed_data", "two", "Data"),
        ("two", "transformed_data", "after", "Data"),
    )

    args = await flow.start()
    await asyncio.wait_for(flow.execute(args), PATIENCE)
    status, steps = await flow.status(args["run_id"])
    assert status == "completed_with_errors"
    assert steps["one"] == ("skipped", "Skipped: upstream did not complete: Two")
    assert steps["two"] == ("skipped", "Skipped: upstream did not complete: One")
    assert steps["after"] == ("skipped", "Skipped: upstream did not complete: Two")
    assert steps["ok_fit"][0] == "completed"


async def test_networks_train_one_at_a_time(make_flow, before_node, monkeypatch):
    """The second one is held back although a place is free, and takes none meanwhile."""
    from app.engine.nets.network import Network

    flow = await make_flow()
    await _network_flow(flow, "a")
    await _network_flow(flow, "b")
    await _model_flow(flow, "tree", before_fit=2)
    others_done = threading.Event()
    training, most = [], []
    fit = Network.fit

    def counted(self, *args, **kwargs):
        training.append(1)
        most.append(len(training))
        try:
            # Everything but the other network finishes while this one trains.
            assert others_done.wait(PATIENCE)
            return fit(self, *args, **kwargs)
        finally:
            training.pop()

    waiting_for = set(flow.ids.values()) - {flow.ids["a_fit"], flow.ids["b_fit"]}
    set_status = runner.NodeRepository.sync_set_status

    def record(node_id, status):
        set_status(node_id, status)
        if status == "completed":
            waiting_for.discard(node_id)
            if not waiting_for:
                others_done.set()

    monkeypatch.setattr(Network, "fit", counted)
    monkeypatch.setattr(runner.NodeRepository, "sync_set_status", staticmethod(record))
    status, steps = await flow.run()
    assert status == "completed", steps
    assert most == [1, 1]


async def test_no_more_nodes_than_the_limit(make_flow, before_node, monkeypatch):
    monkeypatch.setattr(runner, "MAX_NODES", 2)
    flow = await make_flow()
    for i in range(6):
        await flow.add(f"m{i}", "ridge")
    lock, now, most = threading.Lock(), [0], [0]
    pairs = threading.Barrier(2)  # so that two do run together

    def hook(node_id):
        with lock:
            now[0] += 1
            most[0] = max(most[0], now[0])
        pairs.wait(PATIENCE)
        with lock:
            now[0] -= 1

    before_node(hook)
    status, steps = await flow.run()
    assert status == "completed", steps
    assert most == [2]


def test_other_networks_do_not_change_the_dropout_of_one_in_training():
    """Building or using a network draws nothing from the random numbers that dropout uses."""
    import torch

    from app.engine.nets.network import Layer, Network

    def build():
        layers = [Layer("Input", "i", shape=[6]), Layer("Dense", "d", units=2)]
        return Network(layers)

    x = np.ones((3, 6), dtype=np.float32)
    before = torch.random.get_rng_state()
    build().predict(x)
    assert torch.equal(before, torch.random.get_rng_state())
