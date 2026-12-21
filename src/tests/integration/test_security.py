"""Regression tests for cross-account access and filesystem escapes."""

import os
import pickle
import uuid

import pytest
from sqlalchemy import update

from app.db.sql.models.user import User


async def _project(client, user, name="P"):
    h = user["headers"]
    p = (await client.post("/api/v1/projects/", json={"name": name}, headers=h)).json()["id"]
    w = (await client.post(f"/api/v1/workflows/{p}/", json={"name": "W"}, headers=h)).json()["id"]
    return p, w


async def test_updating_a_foreign_project_does_not_take_it_over(client, user_a, user_b):
    pid, _ = await _project(client, user_a, "alice")
    url = f"/api/v1/projects/{pid}"
    r = await client.put(url, json={"name": "hacked"}, headers=user_b["headers"])
    assert r.status_code == 404
    assert (await client.get(url, headers=user_b["headers"])).status_code == 404
    r = await client.get(url, headers=user_a["headers"])
    assert r.status_code == 200 and r.json()["name"] == "alice"
    r = await client.put(url, json={"name": "renamed"}, headers=user_a["headers"])
    assert r.status_code == 200 and r.json()["name"] == "renamed"


async def test_export_checks_the_project_it_exports(client, user_a, user_b):
    pa, _ = await _project(client, user_a)
    pb, _ = await _project(client, user_b)
    r = await client.post(
        f"/api/v1/io/export-project?project_id={pb}",
        json={"project_id": pa},
        headers=user_b["headers"],
    )
    assert r.status_code == 404
    r = await client.post(
        "/api/v1/io/export-project", json={"project_id": pa}, headers=user_a["headers"]
    )
    assert r.status_code == 200 and r.json()["project_id"] == pa


async def test_server_side_exports_are_private(client, user_a, user_b):
    pa, _ = await _project(client, user_a)
    r = await client.post(
        "/api/v1/io/export-project",
        json={"project_id": pa, "folder_path": "x", "file_name": "e"},
        headers=user_a["headers"],
    )
    assert r.status_code == 200
    r = await client.post(
        "/api/v1/io/import-project", json={"path": "x/e.json"}, headers=user_b["headers"]
    )
    assert r.status_code == 404


async def test_bulk_upsert_cannot_point_a_node_at_a_server_file(client, user_a, tmp_path):
    pid, _ = await _project(client, user_a)
    victim = tmp_path / "victim.txt"
    victim.write_text("keep me")
    nid = str(uuid.uuid4())
    node = {
        "id": nid,
        "node_name": "ridge",
        "type": "create_model",
        "payload": {"node_data": str(victim)},
    }
    r = await client.post(
        "/api/v1/projects/multi-project-nodes",
        json=[{"id": pid, "content": [node]}],
        headers=user_a["headers"],
    )
    assert r.status_code == 200
    r = await client.delete(f"/api/v1/nodes/{nid}?with_files=true", headers=user_a["headers"])
    assert r.status_code == 200
    assert victim.exists()


async def test_artifact_removal_ignores_paths_outside_artifact_dir(tmp_path):
    from app.db.sql.repositories.node import _remove_artifact

    victim = tmp_path / "victim.txt"
    victim.write_text("keep me")
    _remove_artifact({"node_data": str(victim)})
    assert victim.exists()


class _Touch:
    def __init__(self, path):
        self.path = path

    def __reduce__(self):
        return (open, (self.path, "w"))


@pytest.mark.parametrize("location", ["outside", "dataset_dir", "other_project"])
async def test_pickles_load_only_from_the_callers_project(tmp_path, location):
    from app.core.config import settings
    from app.engine.configs.const_ import SAVING_DIR
    from app.engine.repositories.execution import EnginePersistence
    from app.services.node_service import NodeService

    folder = {
        "outside": str(tmp_path),
        "dataset_dir": settings.FILE_STORAGE_PATH,
        "other_project": os.path.join(SAVING_DIR, "2"),
    }[location]
    os.makedirs(folder, exist_ok=True)
    marker, evil = str(tmp_path / "marker"), os.path.join(folder, "ridge_1.pkl")
    with open(evil, "wb") as f:
        pickle.dump(_Touch(marker), f)

    assert EnginePersistence.load_data(evil, project_id=1) == "Node not found."
    context = {"project_id": 1, "workflow_id": 1, "node_id": 1}
    for node_type, params in [
        ("create_model", {"model_name": "ridge", "model_path": evil}),
        ("predict", {"fitted_model_path": evil}),
        ("dense", {"path": evil}),
        ("data_loader", {"dataset_path": evil}),
    ]:
        assert NodeService.execute_node(node_type, {**context, **params})["error"]
    assert not os.path.exists(marker)


async def test_nested_params_cannot_override_execution_context(monkeypatch):
    from app.services import node_service

    seen = {}

    class Spy:
        def __init__(self, **kwargs):
            seen.update(kwargs)

        def execute(self):
            return {"message": "ok"}

    monkeypatch.setitem(node_service.NODE_CLASS_REGISTRY, "spy", Spy)
    node_service.NodeService.execute_node(
        "spy", {"project_id": 1, "params": {"project_id": 999, "alpha": 2}}
    )
    assert seen == {"project_id": 1, "alpha": 2}


async def test_nodes_cannot_be_placed_in_a_foreign_workflow(client, user_a, user_b):
    _, wa = await _project(client, user_a)
    pb, _ = await _project(client, user_b)
    h = user_b["headers"]
    body = {"node_name": "ridge"}
    r = await client.post(f"/api/v1/nodes/?project_id={pb}&workflow_id={wa}", json=body, headers=h)
    assert r.status_code == 404
    r = await client.post(
        f"/api/v1/nodes/?project_id={pb}", json={**body, "workflow_id": wa}, headers=h
    )
    assert r.status_code == 404
    node = {"node_name": "ridge", "type": "create_model", "workflow_id": wa}
    await client.post(
        "/api/v1/projects/multi-project-nodes", json=[{"id": pb, "content": [node]}], headers=h
    )
    nodes = (await client.get(f"/api/v1/nodes/?project_id={pb}", headers=h)).json()
    assert [n["workflow_id"] for n in nodes] == [None]


async def test_templates_check_project_ownership(client, user_a, user_b):
    pa, _ = await _project(client, user_a)
    for url, body in [
        ("save-template", {"node": 1, "params": {}, "project_id": pa}),
        ("load-template", {"params": {}, "project_id": pa}),
    ]:
        r = await client.post(f"/api/v1/nodes/{url}", json=body, headers=user_b["headers"])
        assert r.status_code == 404


async def test_the_catalog_comes_with_the_code_and_cannot_be_changed(client, user_a):
    h = user_a["headers"]
    listed = (await client.get("/api/v1/components/", headers=h)).json()
    assert len(listed) == 61
    assert [c["order"] for c in listed] == sorted(c["order"] for c in listed)
    sections = {"inputs", "preprocessors", "core", "models", "networks", "custom", "outputs"}
    assert {c["category_name"] for c in listed} == sections  # the palette's sections
    saver = next(c for c in listed if c["name"] == "node_saver")
    assert saver["outputs"] is None
    one = (await client.get(f"/api/v1/components/{saver['id']}", headers=h)).json()
    assert one == saver
    assert (await client.get("/api/v1/components/99999", headers=h)).status_code == 404
    models = (await client.get("/api/v1/components/category/Models", headers=h)).json()
    assert models and {c["category_name"] for c in models} == {"models"}

    for method, url in [
        ("POST", "/api/v1/components/sync-catalog"),
        ("POST", "/api/v1/components/"),
        ("PUT", f"/api/v1/components/{saver['id']}"),
        ("DELETE", f"/api/v1/components/{saver['id']}"),
        ("DELETE", "/api/v1/components/clear-all"),
    ]:
        assert (await client.request(method, url, json={}, headers=h)).status_code == 405, url
    assert (await client.get("/api/v1/components/")).status_code == 401


async def test_a_node_is_created_from_its_name_alone(client, user_a):
    pid, wid = await _project(client, user_a)
    r = await client.post(
        f"/api/v1/nodes/?project_id={pid}&workflow_id={wid}",
        json={"node_name": "ridge"},
        headers=user_a["headers"],
    )
    assert r.status_code == 201, r.text


