"""Object-level authorization: a user may only touch resources under a project
they own.  Every cross-account request must look exactly like "not found"."""

import pytest


@pytest.fixture
async def a_resources(client, user_a):
    """A project + workflow + node owned by user A."""
    h = user_a["headers"]
    p = (await client.post("/api/v1/projects/", json={"name": "A"}, headers=h)).json()
    w = (await client.post(f"/api/v1/workflows/{p['id']}/", json={"name": "wf"}, headers=h)).json()
    n = await client.post(
        f"/api/v1/nodes/?project_id={p['id']}&workflow_id={w['id']}",
        json={"node_name": "data_loader", "params": {"dataset_name": "iris"}},
        headers=h,
    )
    assert n.status_code == 201, n.text
    return {"project": p, "workflow": w, "node": n.json()}


def _cross_account_requests(pid: int, wid: int, node_pk: int):
    return [
        ("GET", f"/api/v1/projects/{pid}"),
        ("PUT", f"/api/v1/projects/{pid}"),
        ("DELETE", f"/api/v1/projects/{pid}"),
        ("GET", f"/api/v1/workflows/{pid}/"),
        ("GET", f"/api/v1/workflows/{pid}/{wid}"),
        ("PUT", f"/api/v1/workflows/{pid}/{wid}"),
        ("DELETE", f"/api/v1/workflows/{pid}/{wid}"),
        ("POST", f"/api/v1/workflows/{pid}/{wid}/clone"),
        ("POST", f"/api/v1/workflows/{pid}/{wid}/run"),
        ("GET", f"/api/v1/workflows/{pid}/{wid}/snapshots"),
        ("POST", f"/api/v1/workflows/{pid}/{wid}/snapshots"),
        ("GET", f"/api/v1/nodes/?project_id={pid}"),
        ("GET", f"/api/v1/nodes/{node_pk}"),
        ("PUT", f"/api/v1/nodes/{node_pk}"),
        ("DELETE", f"/api/v1/nodes/{node_pk}"),
        ("DELETE", f"/api/v1/nodes/clear-project/?project_id={pid}"),
    ]


async def test_other_user_gets_404_everywhere(client, user_b, a_resources):
    pid = a_resources["project"]["id"]
    wid = a_resources["workflow"]["id"]
    node_pk = a_resources["node"]["id"]
    hb = user_b["headers"]

    for method, path in _cross_account_requests(pid, wid, node_pk):
        resp = await client.request(method, path, headers=hb, json={})
        assert resp.status_code == 404, f"{method} {path} → {resp.status_code}, expected 404"

    # The node still exists for its real owner.
    assert (
        await client.get(f"/api/v1/nodes/{node_pk}", headers=user_b["headers"])
    ).status_code == 404


async def test_owner_can_access(client, user_a, a_resources):
    pid = a_resources["project"]["id"]
    wid = a_resources["workflow"]["id"]
    node_pk = a_resources["node"]["id"]
    h = user_a["headers"]

    assert (await client.get(f"/api/v1/projects/{pid}", headers=h)).status_code == 200
    assert (await client.get(f"/api/v1/workflows/{pid}/{wid}", headers=h)).status_code == 200
    assert (await client.get(f"/api/v1/nodes/{node_pk}", headers=h)).status_code == 200
    assert (await client.get(f"/api/v1/nodes/?project_id={pid}", headers=h)).status_code == 200


async def test_node_list_requires_project_id(client, user_a):
    r = await client.get("/api/v1/nodes/", headers=user_a["headers"])
    assert r.status_code in (400, 422)  # project_id is a required query param
