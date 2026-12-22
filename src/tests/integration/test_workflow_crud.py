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


async def test_a_workflow_has_a_description_that_its_copy_keeps(client, user_a, project):
    pid, h = project["id"], user_a["headers"]
    r = await client.post(
        f"/api/v1/workflows/{pid}/", json={"name": "W", "description": "Tries SVC"}, headers=h
    )
    assert r.status_code == 201 and r.json()["description"] == "Tries SVC"
    wid = r.json()["id"]

    r = await client.put(
        f"/api/v1/workflows/{pid}/{wid}", json={"description": "SVC, 64 px"}, headers=h
    )
    assert r.json()["description"] == "SVC, 64 px" and r.json()["name"] == "W"

    copy = await client.post(f"/api/v1/workflows/{pid}/{wid}/clone", json={"name": "C"}, headers=h)
    assert copy.json()["description"] == "SVC, 64 px"  # kept when none is given
    other = await client.post(
        f"/api/v1/workflows/{pid}/{wid}/clone", json={"name": "D", "description": ""}, headers=h
    )
    assert other.json()["description"] == ""  # an empty one is a choice too
    listed = (await client.get(f"/api/v1/workflows/{pid}/", headers=h)).json()
    assert {w["name"]: w["description"] for w in listed} == {
        "W": "SVC, 64 px",
        "C": "SVC, 64 px",
        "D": "",
    }


async def test_snapshot_save_list_restore(client, user_a, project, workflow):
    pid, wid = project["id"], workflow["id"]
    h = user_a["headers"]

    r = await client.post(f"/api/v1/workflows/{pid}/{wid}/snapshots", headers=h)
    assert r.status_code == 200, r.text
    v1 = r.json()["version"]

    r = await client.post(f"/api/v1/workflows/{pid}/{wid}/snapshots?label=second", headers=h)
    assert r.status_code == 200
    assert r.json()["version"] == v1 + 1

    r = await client.get(f"/api/v1/workflows/{pid}/{wid}/snapshots", headers=h)
    assert r.status_code == 200
    assert len(r.json()) == 2
    first = next(s["id"] for s in r.json() if s["version"] == v1)

    r = await client.post(f"/api/v1/workflows/{pid}/{wid}/snapshots/{first}/restore", headers=h)
    assert r.status_code == 200
    assert r.json()["current_version"] == v1

    async def current(version):
        r = await client.put(
            f"/api/v1/workflows/{pid}/{wid}", json={"current_version": version}, headers=h
        )
        assert r.status_code == 200, r.text
        listed = (await client.get(f"/api/v1/workflows/{pid}/{wid}/snapshots", headers=h)).json()
        return [s["version"] for s in listed if s["is_current"]]

    assert await current(v1 + 1) == [v1 + 1]
    assert await current(99) == []
    await client.put(f"/api/v1/workflows/{pid}/{wid}", json={"name": "Renamed"}, headers=h)
    assert await current(v1) == [v1] and await current(None) == []


async def test_run_status_unknown_run_is_404(client, user_a):
    r = await client.get(
        "/api/v1/workflows/runs/0192f0c1-2b3a-7c4d-8e5f-000000000001", headers=user_a["headers"]
    )
    assert r.status_code == 404


async def test_ten_versions_are_kept_and_the_least_used_goes_first(
    client, user_a, user_b, project, workflow
):
    h = user_a["headers"]
    url = f"/api/v1/workflows/{project['id']}/{workflow['id']}/snapshots"
    ids = [(await client.post(f"{url}?label=v{i}", headers=h)).json()["id"] for i in range(1, 11)]

    # Going back to version 1 makes it the most recently used, and keeps the later ones.
    assert (await client.post(f"{url}/{ids[0]}/restore", headers=h)).is_success
    r = await client.post(f"{url}?label=v11", headers=h)
    assert r.status_code == 409
    assert r.json()["detail"]["candidate"]["id"] == ids[1]
    assert (await client.post(f"{url}?evict_id={ids[5]}", headers=h)).status_code == 409
    r = await client.post(f"{url}?label=v11&evict_id={ids[1]}", headers=h)
    assert r.status_code == 200 and r.json()["version"] == 11
    listed = (await client.get(url, headers=h)).json()
    assert [s["label"] for s in listed][:2] == ["v11", "v1"]
    assert len(listed) == 10 and ids[1] not in {s["id"] for s in listed}

    assert (await client.delete(f"{url}/{ids[9]}", headers=user_b["headers"])).status_code == 404
    assert (await client.delete(f"{url}/{ids[9]}", headers=h)).is_success
    assert len((await client.get(url, headers=h)).json()) == 9
