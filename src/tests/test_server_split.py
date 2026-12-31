"""What users install works without the server's code, and the server never runs without accounts."""

import importlib
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
import tomllib
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

SRC = Path(__file__).parents[1]
SERVER_ONLY = {
    "server",
    "asyncpg",
    "bcrypt",
    "celery",
    "email_validator",
    "jose",
    "kombu",
    "passlib",
    "prometheus_client",
    "prometheus_fastapi_instrumentator",
    "psycopg2",
    "redis",
    "slowapi",
}


def _run(code, **env):
    env = {**os.environ, "PYTHONPATH": str(SRC), **env}
    return subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, env=env, timeout=90
    )


def test_the_app_imports_nothing_of_the_server():
    found = [
        f"{path.relative_to(SRC)}: {name}"
        for path in (SRC / "app").rglob("*.py")
        for name in re.findall(r"^\s*(?:from|import) (\w+)", path.read_text("utf-8"), re.M)
        if name in SERVER_ONLY
    ]
    assert found == []


def test_the_app_starts_where_the_server_is_not_installed(tmp_path):
    code = f"""
import sys


class NoServer:
    @staticmethod
    def find_spec(name, path=None, target=None):
        if name.partition(".")[0] in {SERVER_ONLY!r}:
            raise ModuleNotFoundError(name, name=name)


sys.meta_path.insert(0, NoServer)
import asyncio
import app.engine.runner, app.services.node_service
from app.main import app
from httpx import ASGITransport, AsyncClient


def client(address):
    return AsyncClient(transport=ASGITransport(app, client=(address, 5)), base_url="http://localhost")


async def main():
    async with app.router.lifespan_context(app):
        async with client("127.0.0.1") as here:
            mode = (await here.get("/api/v1/health")).json()["mode"]
            print(mode, (await here.get("/api/v1/projects/")).status_code)
            login = await here.post("/api/v1/auth/login")
            print(login.status_code, (await here.get("/docs")).status_code)
        async with client("192.168.1.9") as elsewhere:
            print((await elsewhere.get("/api/v1/projects/")).status_code)


if __name__ == "__main__":
    asyncio.run(main())
"""
    done = _run(code, LOCAL_DATA_DIR=str(tmp_path))
    said = [line for line in done.stdout.splitlines() if re.match(r"\w+ \d+$|\d+$|\d+ \d+$", line)]
    assert said == ["local 200", "404 200", "403"], done.stderr[-2000:]


def test_the_installer_leaves_the_servers_libraries_out():
    listed = (SRC.parent / "installer" / "requirements.txt").read_text("utf-8")
    names = {n.lower().replace("-", "_") for n in re.findall(r"^([\w.-]+)", listed, re.M)}
    assert not names & (SERVER_ONLY | {"python_jose", "psycopg2_binary"})


def test_the_server_must_come_before_the_app():
    done = _run("import app.core.storage\nimport server")
    assert "Import 'server' before app.core.storage" in done.stderr


@pytest.fixture(params=["main", "serving"])
def server_app(request):
    return importlib.import_module(f"server.{request.param}").app


def _requests(app):
    for route in app.routes:
        if isinstance(route, APIRoute) and route.path.startswith("/api/v1/"):
            path = re.sub(r"\{\w+\}", "0192f0c1-2b3a-7c4d-8e5f-000000000001", route.path)
            for method in route.methods:
                yield method, path


def test_every_endpoint_of_the_server_asks_who_it_is(server_app):
    client = TestClient(server_app)
    open_to_all = {
        "/api/v1/health",
        "/api/v1/auth/register",
        "/api/v1/auth/login",
        "/api/v1/auth/refresh",
        "/api/v1/auth/logout",
        "/api/v1/auth/recovery/question",
        "/api/v1/auth/recovery/reset",
    }
    # Programs have a key instead of an account, see ``test_server_inference.py``.
    asked = [
        (m, p)
        for m, p in _requests(server_app)
        if p not in open_to_all and not p.startswith("/api/v1/predict/")
    ]
    assert len(asked) > 50
    answers = {(m, p): client.request(m, p).status_code for m, p in asked}
    assert {k: v for k, v in answers.items() if v != 401} == {}


def test_a_server_without_its_sign_in_lets_nobody_in(server_app, monkeypatch):
    monkeypatch.setattr(server_app, "dependency_overrides", {})
    assert TestClient(server_app).get("/api/v1/projects/").status_code == 401


def test_the_server_shows_no_one_its_folders(server_app):
    paths = {p for _, p in _requests(server_app)}
    assert not [p for p in paths if "/folders" in p or "/installation" in p]


def test_nginx_sends_what_only_the_serving_application_has_there():
    from server.main import app as main
    from server.serving import app as serving

    conf = (SRC / "docker" / "nginx" / "default.conf").read_text("utf-8")
    [there] = re.findall(r"location ~ (\S+) \{", conf)
    only = {p for _, p in _requests(serving)} - {p for _, p in _requests(main)}
    assert only and all(re.match(there, p) for p in only)
    assert not re.match(there, "/api/v1/projects/")


def test_the_public_port_only_lets_predictions_through():
    from server.serving import app as serving

    conf = (SRC / "docker" / "nginx" / "public.conf").read_text("utf-8")
    assert re.findall(r"location ([^@{]\S*)", conf) == ["/", "~"]
    [there] = re.findall(r'location ~ "(\S+)" \{', conf)
    [public] = {p for _, p in _requests(serving) if re.match(there, p)}
    assert public.startswith("/api/v1/predict/")
    assert "proxy_pass $serving/api/v1/predict/$1;" in conf  # not the address that was sent


def test_a_worker_leaves_the_runs_it_cannot_start_to_others():
    from server.celery_app import celery_app

    # Late acknowledgement: what runs counts too, so this is one message for each process.
    assert celery_app.conf.task_acks_late is True
    assert celery_app.conf.worker_prefetch_multiplier == 1


def test_vercel_gets_the_versions_that_are_tested():
    root = Path(__file__).resolve().parents[2]
    tested = (root / "src" / "requirements.txt").read_text(encoding="utf-8").splitlines()
    project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    names = {re.sub(r"\[.*?\]", "", line.strip()) for line in tested}
    wanted = {re.sub(r"\[.*?\]", "", line) for line in project["dependencies"]}
    assert wanted <= names
