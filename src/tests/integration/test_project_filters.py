"""The projects list says which models and datasets the nodes of each project use."""

import pytest

from app.core.catalog import dataset_of


async def _listed(client, headers):
    r = await client.get("/api/v1/projects/", headers=headers)
    assert r.status_code == 200, r.text
    return {p["id"]: (p["models"], p["datasets"]) for p in r.json()}


async def test_models_and_datasets_come_from_the_nodes(client, user_b, make_flow):
    flow, empty = await make_flow(), await make_flow()
    await flow.add("load", "data_loader", params={"dataset_name": "iris"})
    await flow.add("svc", "svc")
    await flow.add("again", "svc")
    await flow.add("net", "sequential_model")
    await flow.add("none", "data_loader")
    # A second workflow of the same project counts too.
    w = await client.post(f"/api/v1/workflows/{flow.pid}/", json={"name": "2"}, headers=flow.h)
    first, flow.wid = flow.wid, w.json()["id"]
    await flow.add("file", "data_loader", params={"dataset_path": "sales.csv"})
    await flow.add("ridge", "ridge")

    assert await _listed(client, flow.h) == {
        flow.pid: (["Neural network", "Ridge Regression", "SVC"], ["iris", "sales.csv"]),
        empty.pid: ([], []),
    }
    assert await _listed(client, user_b["headers"]) == {}

    # Nothing is stored apart from the nodes, so it follows them.
    r = await client.delete(f"/api/v1/workflows/{flow.pid}/{first}", headers=flow.h)
    assert r.status_code == 200, r.text
    assert (await _listed(client, flow.h))[flow.pid] == (["Ridge Regression"], ["sales.csv"])


@pytest.mark.parametrize(
    "params, name",
    [
        ({}, None),
        ({"dataset_name": None, "dataset_path": ""}, None),
        ({"dataset_name": "iris", "dataset_path": ""}, "iris"),
        ({"dataset_name": "iris", "dataset_path": "a.csv"}, "a.csv"),
        ({"dataset_path": "C:\\data\\a.csv"}, "a.csv"),
        ({"dataset_path": "/data/a.csv"}, "a.csv"),
    ],
)
def test_the_name_of_a_dataset(params, name):
    assert dataset_of(params) == name
