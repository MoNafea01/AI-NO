"""While a run lasts, only the flows that it runs cannot be changed."""

import pytest

pytestmark = pytest.mark.asyncio
REFUSED = "This flow is running. Wait until it ends, or stop it"


async def _two_flows(make_flow):
    """a_load → a_split and b_load → b_split, which are not connected to each other."""
    flow = await make_flow()
    for name in "ab":
        await flow.add(f"{name}_load", "data_loader", params={"dataset_name": "iris"})
        await flow.add(f"{name}_split", "train_test_splitter")
        await flow.wire((f"{name}_load", "X", f"{name}_split", "X"))
    return flow


async def _edit(flow, key, **values):
    edit = [{"id": flow.ids[key], **values}]
    return await flow.c.put(
        "/api/v1/nodes/", params={"project_id": flow.pid}, json=edit, headers=flow.h
    )


async def _used(flow, run_id):
    run = (await flow.c.get(f"/api/v1/workflows/runs/{run_id}", headers=flow.h)).json()
    names = {v: k for k, v in flow.ids.items()}
    return {names[i] for i in run["node_ids"]}


async def test_the_flow_that_runs_cannot_be_changed(make_flow):
    flow = await _two_flows(make_flow)
    args = await flow.start("a_split")
    assert await _used(flow, args["run_id"]) == {"a_load", "a_split"}

    url = f"/api/v1/nodes/{flow.ids['a_load']}"
    refused = [
        await _edit(flow, "a_split", in_ports={}),
        await _edit(flow, "a_load", params={"dataset_name": "wine"}),
        await flow.c.put(url, json={"params": {"dataset_name": "wine"}}, headers=flow.h),
        await flow.c.delete(url, headers=flow.h),
    ]
    assert [(r.status_code, r.json()["detail"]) for r in refused] == [(409, REFUSED)] * 4
    # How it looks is no part of its result.
    assert (await _edit(flow, "a_load", location_x=5, displayed_name="Mine")).status_code == 200

    await flow.execute(args)
    status, steps = await flow.status(args["run_id"])
    assert status == "completed" and set(steps) == {"a_load", "a_split"}
    assert (await _edit(flow, "a_split", in_ports={})).status_code == 200
    assert (await flow.c.delete(url, headers=flow.h)).status_code == 200


async def test_the_other_flow_can_be_changed_and_the_run_does_not_notice(make_flow):
    flow = await _two_flows(make_flow)
    assert (await flow.run())[0] == "completed"
    args = await flow.start("a_split")

    assert (await _edit(flow, "b_load", params={"dataset_name": "wine"})).status_code == 200
    r = await flow.c.delete(f"/api/v1/nodes/{flow.ids['b_split']}", headers=flow.h)
    assert r.status_code == 200
    # Also a new node after one that runs: it waits for the next run.
    await flow.add("late", "train_test_splitter")
    await flow.wire(("a_load", "X", "late", "X"))

    await flow.execute(args)
    status, steps = await flow.status(args["run_id"])
    assert status == "completed" and set(steps) == {"a_split"}
    assert (await flow.run())[1].keys() == {"b_load", "late"}


async def test_a_run_of_everything_leaves_finished_flows_alone(make_flow):
    flow = await _two_flows(make_flow)
    await flow.run("a_split")
    args = await flow.start()
    assert await _used(flow, args["run_id"]) == {"b_load", "b_split"}
    assert (await _edit(flow, "a_load", params={"dataset_name": "wine"})).status_code == 200
    await flow.execute(args)
    assert set((await flow.status(args["run_id"]))[1]) == {"b_load", "b_split"}


async def test_a_cancelled_run_lets_go(make_flow):
    flow = await _two_flows(make_flow)
    args = await flow.start()
    assert (await _edit(flow, "b_split", in_ports={})).status_code == 409
    await flow.c.post(f"/api/v1/workflows/runs/{args['run_id']}/cancel", headers=flow.h)
    assert (await _edit(flow, "b_split", in_ports={})).status_code == 200


async def test_a_saved_version_does_not_replace_nodes_that_run(make_flow):
    flow = await _two_flows(make_flow)
    url = f"/api/v1/workflows/{flow.pid}/{flow.wid}/snapshots"
    version = (await flow.c.post(url, headers=flow.h)).json()["id"]
    await flow.start("a_split")
    r = await flow.c.post(f"{url}/{version}/restore", headers=flow.h)
    assert (r.status_code, r.json()["detail"]) == (409, REFUSED)


async def test_a_workflow_that_runs_cannot_be_deleted(make_flow):
    flow = await _two_flows(make_flow)
    args = await flow.start("a_split")
    workflow, project = f"/api/v1/workflows/{flow.pid}/{flow.wid}", f"/api/v1/projects/{flow.pid}"

    async def delete_all():
        return [
            await flow.c.delete(workflow, headers=flow.h),
            await flow.c.delete(project, headers=flow.h),
            await flow.c.post(
                "/api/v1/projects/bulk-delete", json={"ids": [flow.pid]}, headers=flow.h
            ),
        ]

    assert [r.status_code for r in await delete_all()] == [409] * 3
    await flow.execute(args)
    assert (await flow.status(args["run_id"]))[0] == "completed"
    assert [r.status_code for r in await delete_all()] == [200] * 3
