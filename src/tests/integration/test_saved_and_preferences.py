"""What Node Savers keep, the look kept with an account, and upgrading a local database."""

import re
import sqlite3

import joblib

from app.db.sql.setup import prepare_local_database

NODES = "/api/v1/nodes"
LOOK = "/api/v1/preferences/"


async def _saved(flow):
    r = await flow.c.get(f"{NODES}/saved", params={"project_id": flow.pid}, headers=flow.h)
    assert r.status_code == 200, r.text
    return r.json()


async def test_saved_results_are_listed_used_downloaded_and_deleted(user_b, make_flow, tmp_path):
    flow = await make_flow()
    await flow.add("load", "data_loader", params={"dataset_name": "iris"})
    await flow.add("model", "ridge", params={"alpha": 3.0})
    for key in ("X", "y", "m"):
        await flow.add(key, "node_saver", params={"file_name": "الموديل.pkl"} if key == "m" else {})
    await flow.wire(
        ("load", "0:0", "X", "Data"), ("load", "0:1", "y", "Data"), ("model", "0:0", "m", "Node")
    )
    status, steps = await flow.run()
    assert status == "completed", steps
    saved = {s["path"]: s for s in await _saved(flow)}
    assert len(saved) == 3  # X and y come from one node, and do not overwrite each other
    assert sorted(s["kind"] for s in saved.values()) == ["data", "data", "model"]
    path = "saved/الموديل.pkl"
    assert saved[path]["name"] == "الموديل" and saved[path]["node_name"] == "ridge"
    await flow.run()
    assert len(await _saved(flow)) == 3  # running again replaces them

    await flow.add("back", "node_loader", params={"saved_id": saved[path]["id"]})
    await flow.run()
    assert flow.data("back").alpha == 3.0

    url = f"{NODES}/saved/{saved[path]['id']}"
    r = await flow.c.get(f"{url}/download", headers=flow.h)
    (tmp_path / "x.pkl").write_bytes(r.content)
    assert joblib.load(tmp_path / "x.pkl").alpha == 3.0

    here = {"level": "project", "project_id": flow.pid, "workflow_id": flow.wid, "name": "x"}
    for method, end in (("GET", "/download"), ("DELETE", ""), ("POST", "/move"), ("POST", "/copy")):
        body = here if method == "POST" else None
        r = await flow.c.request(method, url + end, json=body, headers=user_b["headers"])
        assert r.status_code == 404, end

    assert (await flow.c.delete(url, headers=flow.h)).is_success
    assert path not in {s["path"] for s in await _saved(flow)}
    assert (await flow.c.get(f"{url}/download", headers=flow.h)).status_code == 404


async def test_a_server_never_saves_outside_the_project(make_flow, tmp_path):
    flow = await make_flow()
    await flow.add("load", "data_loader", params={"dataset_name": "iris"})
    await flow.add("save", "node_saver", params={"node_path": str(tmp_path / "out")})
    await flow.wire(("load", "0:0", "save", "Data"))
    _, steps = await flow.run()
    assert steps["save"][0] == "failed"
    assert not (tmp_path / "out").exists() and not await _saved(flow)
    assert (await flow.c.get("/api/v1/folders/", headers=flow.h)).status_code == 404


async def test_split_and_join_two_or_four(make_flow):
    flow = await make_flow()
    await flow.add("load", "data_loader", params={"dataset_name": "iris"})
    await flow.add("split", "train_test_splitter")
    for key, count in (("two", 2), ("four", 4)):
        await flow.add(f"join {key}", "joiner")
        await flow.add(f"parts {key}", "splitter")
        await flow.wire(
            *[("split", f"0:{i}", f"join {key}", str(i + 1)) for i in range(count)], out_ports=False
        )
        await flow.wire((f"join {key}", "0:0", f"parts {key}", "data"), out_ports=False)
    await flow.wire(("load", "0:0", "split", "X"), ("load", "0:1", "split", "y"), out_ports=False)
    await flow.add("three", "joiner")
    await flow.wire(*[("split", f"0:{i}", "three", str(i + 1)) for i in range(3)], out_ports=False)
    _, steps = await flow.run()
    assert steps["parts two"][0] == steps["parts four"][0] == "completed", steps
    assert steps["three"][0] == "failed" and "two or four" in steps["three"][1]

    from app.engine.repositories.execution import EnginePersistence

    def port(key, ref):
        return EnginePersistence.load_port(f"{flow.ids[key]}:{ref}", flow.pid)

    for i in range(4):  # the same part, in "x4" and on its own
        expected = port("split", f"0:{i}").shape
        assert port("parts four", f"1:{i}").shape == expected
        assert port("parts four", f"{i + 2}:0").shape == expected


async def test_the_newer_look_is_kept(client, user_a, user_b):
    h = user_a["headers"]
    assert (await client.get(LOOK, headers=h)).json() == {"appearance": {}, "updated_at": None}

    async def put(theme, time, headers=h):
        body = {"appearance": {"theme": theme}, "updated_at": time}
        return await client.put(LOOK, json=body, headers=headers)

    assert (await put("metro", "2026-12-20T10:00:00.000Z")).json()["appearance"] == {
        "theme": "metro"
    }
    # An older copy, from another browser, gets the saved one back instead of replacing it.
    for time in ("2026-12-20T09:59:59Z", "2026-12-20T11:30:00+02:00", "2026-12-20T09:00:00"):
        assert (await put("circuit", time)).json()["appearance"] == {"theme": "metro"}
    assert (await put("circuit", "2026-12-20T10:00:00.001Z")).is_success
    assert (await client.get(LOOK, headers=h)).json()["appearance"] == {"theme": "circuit"}

    theirs = (await client.get(LOOK, headers=user_b["headers"])).json()
    assert theirs["updated_at"] is None
    assert (await client.get(LOOK)).status_code == 401
    assert (await put("x" * 20_000, "2027-01-01T00:00:00Z")).status_code == 422
    assert (await put("metro", None)).status_code == 422


def test_an_existing_local_database_is_upgraded(tmp_path):
    file = tmp_path / "aino.db"
    url = f"sqlite:///{file.as_posix()}"
    prepare_local_database(url)
    with sqlite3.connect(file) as db:  # before preferences, "last used" and the catalog file
        db.execute("ALTER TABLE nodes ADD COLUMN task VARCHAR(255)")
        db.execute("ALTER TABLE nodes ADD COLUMN type VARCHAR(255)")
        db.execute("ALTER TABLE users DROP COLUMN preferences")
        db.execute("DROP TABLE saved_nodes")
        db.execute("DROP TABLE subflow_versions")
        # A column with a foreign key cannot be dropped, so the empty table is made again.
        (made,) = db.execute("SELECT sql FROM sqlite_master WHERE name = 'nodes'").fetchone()
        db.execute("DROP TABLE nodes")
        lines = [line for line in made.split("\n") if "parent_id" not in line]
        made = "\n".join(line for line in lines if "origin_id" not in line)
        db.execute(re.sub(r",\s*\)\s*$", ")", made))
        db.execute("CREATE INDEX ix_nodes_workflow_id ON nodes (workflow_id)")
        db.execute("ALTER TABLE projects DROP COLUMN kind")
        db.execute("ALTER TABLE projects DROP COLUMN deleted_version")
        db.execute(
            "CREATE TABLE node_templates (id CHAR(32) PRIMARY KEY, user_id CHAR(32) NOT NULL"
            " REFERENCES users (id) ON DELETE CASCADE, name VARCHAR(255) NOT NULL,"
            " description TEXT NOT NULL, node_name VARCHAR(255) NOT NULL,"
            " type VARCHAR(255) NOT NULL, params JSON NOT NULL,"
            " created_at DATETIME NOT NULL, updated_at DATETIME NOT NULL)"
        )
        db.execute("ALTER TABLE workflow_snapshots DROP COLUMN last_used_at")
        db.execute("CREATE TABLE categories (id INTEGER PRIMARY KEY, name VARCHAR(255) NOT NULL)")
        db.execute(
            "CREATE TABLE components (id BIGINT PRIMARY KEY, name VARCHAR(255) NOT NULL,"
            " api_call VARCHAR(100) NOT NULL,"
            " category_id INTEGER REFERENCES categories (id) ON DELETE SET NULL)"
        )
        db.execute(
            "ALTER TABLE nodes ADD COLUMN component_id BIGINT"
            " REFERENCES components (id) ON DELETE SET NULL"
        )
        db.execute("CREATE INDEX ix_nodes_component_id ON nodes (component_id)")
        db.execute("INSERT INTO categories VALUES (1, 'models')")
        db.execute("INSERT INTO components VALUES (13, 'svc', '/x', 1)")
        db.execute("UPDATE alembic_version SET version_num = 'd9e0f1a2b3c4'")
        now = "2026-12-20 10:00:00"
        db.execute(
            "INSERT INTO users (id, email, hashed_password, is_active, is_admin, created_at,"
            " updated_at) VALUES ('u', 'local@localhost', '!', 1, 1, ?, ?)",
            (now, now),
        )
        db.execute(
            "INSERT INTO projects (id, name, user_id, created_at, updated_at)"
            " VALUES ('p', 'P', 'u', ?, ?)",
            (now, now),
        )
        db.execute(
            "INSERT INTO workflows (id, name, project_id, created_at, updated_at)"
            " VALUES ('w', 'W', 'p', ?, ?)",
            (now, now),
        )
        db.execute(
            "INSERT INTO workflow_snapshots (id, workflow_id, version, snapshot, created_at,"
            " updated_at) VALUES ('s', 'w', 1, '[]', ?, ?)",
            (now, now),
        )
        db.execute(
            "INSERT INTO nodes (id, node_name, project_id, workflow_id, component_id, type, task,"
            " status, created_at, updated_at)"
            " VALUES ('n', 'svc', 'p', 'w', 13, 'create_model', 'classification', 'completed', ?, ?)",
            (now, now),
        )
        db.execute(  # deleted in cascade with its node
            "INSERT INTO execution_cache (project_id, workflow_id, node_id, hash, created_at,"
            " updated_at) VALUES ('p', 'w', 'n', 'h', ?, ?)",
            (now, now),
        )
    db.close()
    prepare_local_database(url)
    with sqlite3.connect(file) as db:
        assert db.execute("SELECT preferences FROM users").fetchall() == [(None,)]
        assert db.execute("SELECT id, last_used_at FROM workflow_snapshots").fetchall() == [
            ("s", now)
        ]
        assert db.execute("SELECT count(*) FROM projects").fetchone() == (1,)
        # Rebuilding "nodes" without its catalog column keeps what refers to it.
        assert db.execute("SELECT id, node_name FROM nodes").fetchall() == [("n", "svc")]
        assert db.execute("SELECT node_id FROM execution_cache").fetchall() == [("n",)]
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        assert not {"components", "categories", "node_templates"} & tables
        # A node's type and task now come from the catalog, by its name.
        columns = {r[1] for r in db.execute("PRAGMA table_info(nodes)")}
        assert not {"component_id", "type", "task"} & columns
        assert {"parent_id", "origin_id"} <= columns
    db.close()
