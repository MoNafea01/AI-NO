"""Exports and imports must not let a caller pick a path outside their own folder."""

import pytest

BAD = ["../../../../etc", "/etc", "..\\..\\windows", "sub/../../escape"]


@pytest.mark.parametrize("path", BAD)
async def test_paths_outside_the_folder_are_refused(client, user_a, path):
    h = user_a["headers"]
    pid = (await client.post("/api/v1/projects/", json={"name": "P"}, headers=h)).json()["id"]
    r = await client.post(
        "/api/v1/io/export-project", json={"project_id": pid, "folder_path": path}, headers=h
    )
    assert r.status_code == 400, r.text
    r = await client.post("/api/v1/io/import-project", json={"path": f"{path}/x.json"}, headers=h)
    assert r.status_code == 400, r.text
