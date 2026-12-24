"""A server that keeps and edits workflows, and does not run them."""

import pytest

from app.core.config import settings


@pytest.mark.parametrize("allowed", [True, False])
async def test_runs_can_be_turned_off(make_flow, client, user_a, monkeypatch, allowed):
    flow = await make_flow()
    monkeypatch.setattr(settings, "ALLOW_RUNS", allowed)
    h = user_a["headers"]

    assert (await client.get("/api/v1/health")).json()["can_run"] is allowed
    assert (await client.get("/api/v1/sync/projects", headers=h)).json()["can_run"] is allowed
    r = await client.post(f"/api/v1/workflows/{flow.pid}/{flow.wid}/run", json=[], headers=h)
    if not allowed:
        assert r.status_code == 403 and "turned off" in r.json()["detail"]
        assert (await client.get(f"/api/v1/projects/{flow.pid}", headers=h)).status_code == 200
        r = await client.post("/api/v1/projects/", json={"name": "Still editable"}, headers=h)
        assert r.status_code == 201
    else:
        assert r.status_code == 200, r.text


def test_off_unless_asked_for(monkeypatch):
    from server.config import ServerSettings

    monkeypatch.delenv("ALLOW_RUNS")
    assert ServerSettings(_env_file=None).can_run is False


async def test_uploads_can_be_turned_off(make_flow, client, user_a, monkeypatch):
    flow = await make_flow()
    url, h = f"/api/v1/files/?project_id={flow.pid}", user_a["headers"]
    file = {"file": ("a.csv", b"x,y\n1,2\n")}
    assert (await client.post(url, files=file, headers=h)).status_code == 201
    monkeypatch.setattr(settings, "ALLOW_UPLOADS", False)
    assert (await client.get("/api/v1/health")).json()["can_upload"] is False
    r = await client.post(url, files=file, headers=h)
    assert r.status_code == 403 and "turned off" in r.json()["detail"]


def test_the_address_of_a_hosted_database():
    from server.config import ServerSettings

    given = "postgres://me:p%40ss@db.test:6543/mine?sslmode=require&channel_binding=require"
    found = ServerSettings(_env_file=None, DATABASE_URL=given)
    place = "me:p%40ss@db.test:6543/mine"
    assert found.database_url(use_async=True) == f"postgresql+asyncpg://{place}?ssl=require"
    assert found.database_url(use_async=False) == f"postgresql+psycopg2://{place}?sslmode=require"
