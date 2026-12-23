"""Integration-test harness — a real database behind an ASGI client.

Set ``TEST_DATABASE_URL`` to PostgreSQL or to ``sqlite+aiosqlite:///<file>``.

Every endpoint in AI-NO resolves data through ``request.app.state.db_client``,
so these fixtures swap in a session maker bound to a throwaway test database
and drive the app with ``httpx.AsyncClient``.  No Celery, no engine execution.

If ``pytest-asyncio`` / ``httpx`` are missing, or no database is reachable, the
whole package is skipped rather than failing — so ``pytest tests/`` stays green
on a bare checkout.  CI installs ``.[dev]`` and provides a DB via ``DATABASE_URL``.
"""

import os

import pytest
from sqlalchemy import event

pytest.importorskip("pytest_asyncio")
pytest.importorskip("httpx")

import pytest_asyncio  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402
from sqlalchemy.ext.asyncio import (  # noqa: E402
    AsyncSession,
    async_sessionmaker,
)
from sqlalchemy.pool import NullPool  # noqa: E402

DB_URL = (
    os.environ.get("TEST_DATABASE_URL")
    or os.environ.get("DATABASE_URL")
    or "postgresql+asyncpg://postgres:postgres@localhost:5432/aino_test"
)


def _reverse_unordered(engine):
    """Without an ORDER BY, SQLite gives rows the other way round.

    PostgreSQL may give them in any order, and changes it after updates. Code that depends on
    the order without asking for it then fails here every time, not once in a while in CI.
    """
    if engine.dialect.name == "sqlite":

        @event.listens_for(engine, "connect")
        def _on_connect(connection, _record):
            cursor = connection.cursor()
            cursor.execute("PRAGMA reverse_unordered_selects = ON")
            cursor.close()


def _drop_all(connection):
    from app.db.sql.models import SQLAlchemyBase
    from server.models import ServerBase

    ServerBase.metadata.drop_all(connection)  # they refer to the others
    SQLAlchemyBase.metadata.drop_all(connection)


@pytest_asyncio.fixture(scope="session")
async def _engine():
    from app.db.sql.models import SQLAlchemyBase  # imports every model
    from app.db.sql.setup import make_async_engine
    from server.models import ServerBase

    try:
        engine = make_async_engine(
            DB_URL, poolclass=NullPool
        )  # tests and fixtures use different event loops, so connections must not be shared
        _reverse_unordered(engine.sync_engine)
        async with engine.begin() as conn:
            await conn.run_sync(_drop_all)
            await conn.run_sync(SQLAlchemyBase.metadata.create_all)
            await conn.run_sync(ServerBase.metadata.create_all)
    except Exception as exc:  # noqa: BLE001 — missing driver / no DB, not a failure
        pytest.skip(f"No test database usable at {DB_URL}: {exc}", allow_module_level=True)
    yield engine
    async with engine.begin() as conn:
        await conn.run_sync(_drop_all)
    await engine.dispose()


@pytest_asyncio.fixture
async def db_client(_engine):
    return async_sessionmaker(_engine, class_=AsyncSession, expire_on_commit=False)


@pytest.fixture
def sync_db(_engine, monkeypatch):
    """Point the engine layer's synchronous session at the test database."""
    from sqlalchemy.orm import sessionmaker

    from app.db.sql.setup import make_engine
    from app.engine.repositories import db

    url = DB_URL.replace("+asyncpg", "+psycopg2").replace("+aiosqlite", "")
    engine = make_engine(url, poolclass=NullPool)
    _reverse_unordered(engine)
    monkeypatch.setattr(
        db, "_SyncSessionLocal", sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    )


@pytest_asyncio.fixture(autouse=True)
async def _clean_tables(_engine):
    """Wipe all rows between tests for isolation (schema is kept)."""
    from app.db.sql.models import SQLAlchemyBase
    from server.models import ServerBase

    tables = [*SQLAlchemyBase.metadata.sorted_tables, *ServerBase.metadata.sorted_tables]
    yield
    async with _engine.begin() as conn:
        for table in reversed(tables):
            await conn.execute(table.delete())


@pytest_asyncio.fixture
async def app(db_client, sync_db):
    from server.main import app as fastapi_app
    from server.security import limiter

    limiter.enabled = False  # rate limits would make repeated calls flaky
    fastapi_app.state.db_client = db_client
    return fastapi_app


@pytest_asyncio.fixture
async def client(app):
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


async def _register_and_login(client: AsyncClient, email: str, password: str = "secret123") -> dict:
    r = await client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": password,
            "first_name": email.partition("@")[0].title(),
            "recovery_question": "First pet?",
            "recovery_answer": "Luna",
        },
    )
    assert r.status_code == 201, r.text
    r = await client.post("/api/v1/auth/login", data={"username": email, "password": password})
    assert r.status_code == 200, r.text
    tokens = r.json()
    return {
        "email": email,
        "access": tokens["access_token"],
        "refresh": tokens["refresh_token"],
        "headers": {"Authorization": f"Bearer {tokens['access_token']}"},
    }


@pytest_asyncio.fixture
async def user_a(client):
    return await _register_and_login(client, "alice@test.com")


@pytest.fixture
def make_flow(client, user_a, sync_db, monkeypatch):
    """Factory for a Flow in a fresh project; tests run the task body in-process."""
    from server.tasks import execute_workflow

    from .flow import Flow

    async def _make(patch_dispatch=True):
        if patch_dispatch:
            monkeypatch.setattr(execute_workflow, "apply_async", lambda *a, **kw: None)
        h = user_a["headers"]
        p = (await client.post("/api/v1/projects/", json={"name": "P"}, headers=h)).json()
        w = (
            await client.post(f"/api/v1/workflows/{p['id']}/", json={"name": "W"}, headers=h)
        ).json()
        return Flow(client, h, p["id"], w["id"])

    return _make


@pytest_asyncio.fixture
async def user_b(client):
    return await _register_and_login(client, "bob@test.com")
