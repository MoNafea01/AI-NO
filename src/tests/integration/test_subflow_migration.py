"""Subflows were called flows: what was made then still works."""

import json
import sqlite3
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine

import app.db.sql
from app.db.sql.setup import prepare_local_database

FRAME = {"id": "f", "node_name": "flow", "params": {"flow_id": "p", "version": 1}}
PORT = {"id": "i", "node_name": "flow_input", "params": {}}
MODEL = {"id": "m", "node_name": "ridge", "params": {"flow_id": "kept"}}
NOW = "2026-12-20 10:00:00"


def _migrate(url, move, revision):
    folder = Path(app.db.sql.__path__[0]) / "alembic"
    config = Config()
    config.set_main_option("script_location", str(folder).replace("%", "%%"))
    engine = create_engine(url)
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        move(config, revision)
    engine.dispose()


def _insert(db, table, **row):
    marks = ", ".join("?" * len(row))
    row = [json.dumps(v) if isinstance(v, dict | list) else v for v in row.values()], row
    db.execute(f"INSERT INTO {table} ({', '.join(row[1])}) VALUES ({marks})", row[0])


def _entries(db):
    nodes = [
        {"id": i, "node_name": n, "params": json.loads(p)}
        for i, n, p in db.execute("SELECT id, node_name, params FROM nodes ORDER BY id")
    ]
    (saved,) = db.execute("SELECT snapshot FROM workflow_snapshots").fetchone()
    return nodes, json.loads(saved)


def test_flows_become_subflows_and_back(tmp_path):
    file = tmp_path / "aino.db"
    url = f"sqlite:///{file.as_posix()}"
    prepare_local_database(url)
    _migrate(url, command.downgrade, "e7f8a9b0c1d2")
    when = {"created_at": NOW, "updated_at": NOW}
    with sqlite3.connect(file) as db:
        db.execute("PRAGMA foreign_keys = OFF")
        _insert(db, "projects", id="p", name="F", user_id="u", kind="flow", **when)
        _insert(db, "workflows", id="w", name="Flow", project_id="p", **when)
        for n in (FRAME, PORT, MODEL):
            _insert(db, "nodes", **n, status="pending", project_id="p", workflow_id="w", **when)
        _insert(
            db,
            "workflow_snapshots",
            id="s",
            workflow_id="w",
            version=1,
            snapshot=[FRAME, PORT, MODEL],
            last_used_at=NOW,
            **when,
        )
        _insert(
            db,
            "flow_versions",
            id="v",
            project_id="p",
            number=1,
            note="First",
            nodes=[PORT, MODEL],
            inputs=[{"id": "i"}],
            outputs=[],
            **when,
        )

    _migrate(url, command.upgrade, "head")
    frame = {"id": "f", "node_name": "subflow", "params": {"subflow_id": "p", "version": 1}}
    port = {**PORT, "node_name": "subflow_input"}
    with sqlite3.connect(file) as db:
        assert db.execute("SELECT kind FROM projects").fetchall() == [("subflow",)]
        nodes, saved = _entries(db)
        assert nodes == saved == [frame, port, MODEL]
        ((note, inside, inputs, made),) = db.execute(
            "SELECT note, nodes, inputs, created_at FROM subflow_versions"
        )
        assert (note, json.loads(inputs), made[:19]) == ("First", [{"id": "i"}], NOW)
        assert json.loads(inside) == [port, MODEL]

    _migrate(url, command.downgrade, "e7f8a9b0c1d2")
    with sqlite3.connect(file) as db:
        assert db.execute("SELECT kind FROM projects").fetchall() == [("flow",)]
        assert _entries(db) == ([FRAME, PORT, MODEL], [FRAME, PORT, MODEL])
        assert db.execute("SELECT count(*) FROM flow_versions").fetchone() == (1,)
