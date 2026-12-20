"""``/nodes/save`` and ``/nodes/load`` must not let a caller pick a path
outside the project's artifact directory."""

import pytest


@pytest.fixture
async def project(client, user_a):
    r = await client.post("/api/v1/projects/", json={"name": "P"}, headers=user_a["headers"])
    return r.json()


@pytest.mark.parametrize(
    "bad_path",
    [
        "../../../../etc/passwd",
        "/etc/passwd",
        "..\\..\\windows\\win.ini",
        "sub/../../escape.pkl",
    ],
)
async def test_save_rejects_paths_outside_artifact_dir(client, user_a, project, bad_path):
    r = await client.post(
        f"/api/v1/nodes/save?project_id={project['id']}",
        json={"node": {"node_id": 1}, "params": {"node_path": bad_path}},
        headers=user_a["headers"],
    )
    assert r.status_code == 400


async def test_load_rejects_paths_outside_artifact_dir(client, user_a, project):
    r = await client.post(
        f"/api/v1/nodes/load?project_id={project['id']}",
        json={"params": {"node_path": "../../../../etc/passwd"}},
        headers=user_a["headers"],
    )
    assert r.status_code == 400


async def test_save_requires_project_ownership(client, user_b, project):
    r = await client.post(
        f"/api/v1/nodes/save?project_id={project['id']}",
        json={"node": {"node_id": 1}, "params": {"node_path": "x.pkl"}},
        headers=user_b["headers"],
    )
    assert r.status_code == 404
