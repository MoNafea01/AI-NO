"""Regression coverage for the workflow endpoints.

Before the ``get_for_project`` fix, update / delete / clone / every snapshot
route raised ``AttributeError`` (``WorkflowRepository`` had no ``get``) and
returned 500.  These tests exercise the whole surface end to end.
"""

import pytest


@pytest.fixture
async def project(client, user_a):
    r = await client.post("/api/v1/projects/", json={"name": "P1"}, headers=user_a["headers"])
    assert r.status_code == 201, r.text
    return r.json()


@pytest.fixture
async def workflow(client, user_a, project):
    r = await client.post(
        f"/api/v1/workflows/{project['id']}/",
        json={"name": "WF1"},
        headers=user_a["headers"],
    )
    assert r.status_code == 201, r.text
    return r.json()


async def test_workflow_update_delete(client, user_a, project, workflow):
    pid, wid = project["id"], workflow["id"]

    r = await client.put(
        f"/api/v1/workflows/{pid}/{wid}",
        json={"name": "renamed"},
        headers=user_a["headers"],
    )
    assert r.status_code == 200
    assert r.json()["name"] == "renamed"

    r = await client.delete(f"/api/v1/workflows/{pid}/{wid}", headers=user_a["headers"])
    assert r.status_code == 200

    r = await client.get(f"/api/v1/workflows/{pid}/{wid}", headers=user_a["headers"])
    assert r.status_code == 404


async def test_workflow_clone(client, user_a, project, workflow):
    pid, wid = project["id"], workflow["id"]
    r = await client.post(
        f"/api/v1/workflows/{pid}/{wid}/clone",
        json={"name": "WF1 copy"},
        headers=user_a["headers"],
    )
    assert r.status_code == 200, r.text
    assert r.json()["id"] != wid


async def test_snapshot_save_list_restore_undo_redo(client, user_a, project, workflow):
    pid, wid = project["id"], workflow["id"]
    h = user_a["headers"]

    r = await client.post(f"/api/v1/workflows/{pid}/{wid}/snapshots", headers=h)
    assert r.status_code == 200, r.text
    v1 = r.json()["version"]

    r = await client.post(f"/api/v1/workflows/{pid}/{wid}/snapshots?label=second", headers=h)
    assert r.status_code == 200
    v2 = r.json()["version"]
    assert v2 == v1 + 1

    r = await client.get(f"/api/v1/workflows/{pid}/{wid}/snapshots", headers=h)
    assert r.status_code == 200
    assert len(r.json()) == 2

    r = await client.post(f"/api/v1/workflows/{pid}/{wid}/snapshots/undo", headers=h)
    assert r.status_code == 200
    assert r.json()["current_version"] == v1

    r = await client.post(f"/api/v1/workflows/{pid}/{wid}/snapshots/redo", headers=h)
    assert r.status_code == 200
    assert r.json()["current_version"] == v2


async def test_run_status_unknown_run_is_404(client, user_a):
    r = await client.get("/api/v1/workflows/runs/0192f0c1-2b3a-7c4d-8e5f-000000000001", headers=user_a["headers"])
    assert r.status_code == 404
