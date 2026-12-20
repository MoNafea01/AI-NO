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


async def test_only_admins_change_the_catalog(client, db_client, user_a):
    h = user_a["headers"]
    for _ in range(2):  # syncing is open to everyone and repeatable
        r = await client.post("/api/v1/components/sync-catalog", headers=h)
        assert r.status_code == 200, r.text
    new = {"id": 900, "name": "x", "api_call": "/x"}
    requests = [
        ("POST", "/api/v1/components/", new),
        ("PUT", "/api/v1/components/13", {"description": "d"}),
        ("DELETE", "/api/v1/components/13", None),
        ("DELETE", "/api/v1/components/clear-all", None),
    ]
    for method, url, body in requests:
        assert (await client.request(method, url, json=body, headers=h)).status_code == 403
    assert len((await client.get("/api/v1/components/", headers=h)).json()) == 59

    async with db_client() as session:
        await session.execute(
            update(User).where(User.email == user_a["email"]).values(is_admin=True)
        )
        await session.commit()
    for method, url, body in requests:
        r = await client.request(method, url, json=body, headers=h)
        assert r.status_code in (200, 201), f"{method} {url}: {r.text}"


async def test_node_can_be_created_before_the_catalog_is_synced(client, user_a):
    pid, wid = await _project(client, user_a)
    r = await client.post(
        f"/api/v1/nodes/?project_id={pid}&workflow_id={wid}",
        json={"node_name": "ridge"},
        headers=user_a["headers"],
    )
    assert r.status_code == 201, r.text


async def test_catalog_sync_reuses_categories_whatever_their_case(client, user_a, db_client):
    from sqlalchemy import delete, func, select

    from app.db.sql.models.component import Category, Component

    async with db_client() as session:
        await session.execute(delete(Component))
        await session.execute(delete(Category))
        session.add(Category(name="Models", display_name="Models", order=2))  # older databases
        await session.commit()
    for _ in range(2):
        r = await client.post("/api/v1/components/sync-catalog", headers=user_a["headers"])
        assert r.status_code == 200, r.text
    assert r.json()["data"]["created_categories"] == 0
    async with db_client() as session:
        names = (await session.execute(select(Category.name))).scalars().all()
        assert "Models" in names and "models" not in names
        orphaned = select(func.count()).where(Component.category_id.is_(None))
        assert await session.scalar(orphaned) == 0
