"""The public address of endpoints on the user's computer, with a false tunnel instead of ngrok."""

import asyncio

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI

from app.api.v1.endpoints import public as public_routes
from app.api.v1.endpoints.public import public_router
from app.services import offline
from app.services.inference import public as module
from app.services.inference.public import AT_ONCE, PublicAccess, PublicError, _why

from .test_inference_draft import _create
from .test_server_inference import SETOSA, _publish, _trained, app  # noqa: F401

NOTHING = {"address": None, "has_token": False, "flows": {}}


class Store(dict):
    read, write = dict.get, dict.__setitem__

    def delete(self, name):
        self.pop(name, None)


class Tunnel:
    port = None
    starts = 0

    async def start(self, port, token):
        if token == "wrong":
            raise PublicError(_why(f"ERR_NGROK_105 Your authtoken: {token}"))
        self.port, self.starts = port, self.starts + 1
        return "https://made-up.example"

    async def stop(self):
        self.port = None


@pytest.fixture
def tunnel():
    return Tunnel()


@pytest.fixture
def store(monkeypatch):
    store = Store()
    monkeypatch.setattr(module, "credentials", store)
    return store


@pytest_asyncio.fixture
async def access(db_client, tunnel, store, monkeypatch):
    access = PublicAccess(tunnel)
    access.start(db_client)
    monkeypatch.setattr(module, "_LOOKS", 0.05)
    monkeypatch.setattr(public_routes, "public", access)
    monkeypatch.setattr("app.api.v1.endpoints.endpoint.public", access)
    monkeypatch.setattr(offline, "is_on", lambda: False)
    yield access
    await access.stop()


@pytest_asyncio.fixture
async def here(app, access, db_client, user_a):  # noqa: F811
    """The routes that the page uses, as the user who is alone on the computer."""
    local = FastAPI()
    local.state.db_client = db_client
    local.include_router(public_router, prefix="/api/v1")
    local.dependency_overrides = app.dependency_overrides
    transport = httpx.ASGITransport(app=local)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://127.0.0.1", headers=user_a["headers"]
    ) as client:
        yield client


@pytest_asyncio.fixture
async def flow(app, client, user_a):  # noqa: F811
    flow = await _create(await _trained(client, user_a), "predict", name="Iris")
    _, flow.key = await _publish(flow)
    return flow


@pytest_asyncio.fixture
async def outside(tunnel):
    """A program on another computer: what comes out of the tunnel."""
    async with httpx.AsyncClient(timeout=60) as client:

        async def ask(key, name="iris", method="POST", path=None, **sent):
            url = f"http://127.0.0.1:{tunnel.port}{path or f'/api/v1/predict/{name}'}"
            headers = {"Host": "made-up.example", "Authorization": f"Bearer {key}"}
            sent = sent or {"json": {"rows": [SETOSA]}}
            return await client.request(method, url, headers=headers, **sent)

        yield ask


async def test_a_program_elsewhere_gets_an_answer(here, flow, outside, tunnel, store):
    at = f"/api/v1/public/flows/{flow.pid}"
    assert (await here.get("/api/v1/public/")).json() == NOTHING
    r = await here.put(at, json={})
    assert r.status_code == 409 and "Enter the token" in r.json()["detail"]
    r = await here.put(at, json={"token": "wrong"})
    assert r.status_code == 409 and "refused the token" in r.json()["detail"]
    assert store == {} and "wrong" not in r.text

    r = await here.put(at, json={"token": " good "})
    assert r.status_code == 200, r.text
    shown = r.json()
    assert shown["address"] == "https://made-up.example" and shown["has_token"]
    assert list(shown["flows"]) == [flow.pid] and "good" not in r.text
    assert list(store.values()) == ["good"]

    r = await outside(flow.key)
    assert r.status_code == 200, r.text
    assert len(r.json()["predictions"]) == 1
    assert (await outside("aino_wrong")).status_code == 401

    assert (await here.delete(at)).json()["address"] is None
    assert tunnel.port is None
    assert (await here.put(at, json={})).status_code == 200  # the token was kept
    assert (await here.delete("/api/v1/public/token")).json() == NOTHING
    assert store == {} and tunnel.port is None


async def test_nothing_else_is_public(client, user_a, access, flow, outside):
    other = await _create(await _trained(client, user_a, name="B"), "predict", name="Other")
    _, key = await _publish(other)
    await access.turn_on(flow.pid, "good")
    for path in (
        *("/", "/docs", "/openapi.json", "/api/v1/health", "/api/v1/projects/", "/api/v1/public/"),
        *("/api/v1/predict/", "/api/v1/predict/..%2Fprojects", "/api/v1/predict/iris/"),
    ):
        for method in ("GET", "POST"):
            r = await outside(flow.key, method=method, path=path)
            assert (r.status_code, r.json()) == (404, {"detail": "Not found"}), path
    assert (await outside(flow.key, method="GET")).status_code == 405
    private, wrong = await outside(key, name="other"), await outside("aino_wrong")
    assert private.status_code == wrong.status_code == 401
    assert private.json() == wrong.json() == (await outside("x", name="nobody")).json()


async def test_the_limits(access, flow, outside):
    await access.turn_on(flow.pid, "good")
    r = await outside(flow.key, content=b" " * (module.MOST_BYTES + 1))
    assert r.status_code == 413, r.text
    asked = await asyncio.gather(*[outside("aino_wrong") for _ in range(30)])
    codes = [r.status_code for r in asked]
    assert codes.count(429) >= 8 and set(codes) <= {401, 429, 503}

    await access.stop()  # a new start has all its requests again
    await access.turn_on(flow.pid, "good")
    gate = access._listener._server.config.app
    gate.now[flow.pid] = AT_ONCE
    assert (await outside(flow.key)).status_code == 503


async def test_it_ends(client, access, flow, tunnel, monkeypatch):
    async def closed():
        for _ in range(200):
            if access.address is None and tunnel.port is None:
                return True
            await asyncio.sleep(0.02)
        return False

    await access.turn_on(flow.pid, "good")
    monkeypatch.setattr(module, "HOURS", 0.5 / 3600)
    await access.turn_on(flow.pid)  # again: the time starts anew, and the tunnel is the same
    assert tunnel.starts == 1
    assert await closed()

    monkeypatch.setattr(module, "HOURS", 8)
    await access.turn_on(flow.pid)
    at = f"/api/v1/inference/{flow.pid}/endpoint"
    r = await client.patch(at, json={"running": False}, headers=flow.h)
    assert r.status_code == 200 and access.flows() == {}
    assert await closed()

    monkeypatch.setattr(offline, "is_on", lambda: True)
    with pytest.raises(PublicError, match="offline"):
        await access.turn_on(flow.pid)


def test_what_ngrok_says_is_not_repeated():
    said = "authentication failed: ... Your authtoken: 2abcSECRET\r\n\r\nERR_NGROK_{}"
    for code, ours in {"105": "refused the token", "334": "another tunnel", "999": "999"}.items():
        assert ours in _why(said.format(code)) and "SECRET" not in _why(said.format(code))
    assert "internet connection" in _why("failed to connect: 2abcSECRET")
