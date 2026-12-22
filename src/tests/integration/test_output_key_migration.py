"""Connections named an output by its position: what was made then still works, and stays computed."""

import hashlib
import json
import sqlite3

from alembic import command

from app.core.ids import new_id
from app.db.sql.setup import prepare_local_database
from app.engine.dag import compute_node_hash

from .test_subflow_migration import NOW, _insert, _migrate

BEFORE = "b9c0d1e2f3a4"


def _old_hash(name, node_id, inputs):
    """As it was before: with ``out_ports``."""
    parents = [inputs["parents"].get(r.split(":")[0]) for r in inputs["in_ports"].values()]
    content = {k: v for k, v in inputs.items() if k != "parents"} | {
        "node_name": name,
        "node_id": node_id,
        "parent_hashes": sorted(p for p in parents if p),
    }
    text = json.dumps(content, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(text.encode()).hexdigest()


def _hash(name, node_id, inputs):
    keys = ("params", "in_ports", "fingerprint")
    return compute_node_hash(
        name, **{k: inputs[k] for k in keys}, parent_hashes=inputs["parents"], node_id=node_id
    )


def _made(name, node_id, in_ports, out_ports, parents):
    """A node that has run, as it is kept."""
    inputs = {
        "engine": 2,
        "params": {},
        "in_ports": in_ports,
        "out_ports": out_ports,
        "parents": parents,
        "fingerprint": "",
    }
    payload = {
        "exec_inputs": inputs,
        "exec_hash": _old_hash(name, node_id, inputs),
        "node_data": "x",
    }
    ports = {"in_ports": in_ports, "out_ports": out_ports}
    return {"id": node_id, "node_name": name, "params": {}, **ports, "payload": payload}


def _read(db):
    nodes = {
        i: {"node_name": n, "in_ports": json.loads(a), **json.loads(p)}
        for i, n, a, p in db.execute("SELECT id, node_name, in_ports, payload FROM nodes")
    }
    (snapshot,) = db.execute("SELECT snapshot FROM workflow_snapshots").fetchone()
    (inside,) = db.execute("SELECT nodes FROM subflow_versions").fetchone()
    cached = {h for (h,) in db.execute("SELECT hash FROM execution_cache")}
    return nodes, json.loads(snapshot), json.loads(inside), cached


def test_connections_get_keys_and_results_stay_valid(tmp_path):
    file = tmp_path / "aino.db"
    url = f"sqlite:///{file.as_posix()}"
    prepare_local_database(url)
    _migrate(url, command.downgrade, BEFORE)

    load, split, fit = new_id(), new_id(), new_id()
    first = _made("data_loader", load, {}, {"split.X": f"{split}:0:0"}, {})
    parents = {load: first["payload"]["exec_hash"]}
    # "y only", and the first group's X.
    second = _made(
        "train_test_splitter", split, {"X": f"{load}:0:0", "y": f"{load}:2:0"}, {}, parents
    )
    parents = {split: second["payload"]["exec_hash"]}
    ports = {"X": f"{split}:2:0", "y": f"{split}:0:2", "Model": "gone:0:0"}
    third = _made("model_fitter", fit, ports, {}, parents)
    third["payload"]["exec_inputs"]["parents"] = {split: "an earlier one"}
    nodes = [first, second, third]
    drawn = [{k: v for k, v in n.items() if k != "payload"} for n in nodes]
    when = {"created_at": NOW, "updated_at": NOW}
    with sqlite3.connect(file) as db:
        db.execute("PRAGMA foreign_keys = OFF")
        _insert(db, "projects", id="p", name="P", user_id="u", **when)
        _insert(db, "workflows", id="w", name="W", project_id="p", **when)
        for n in nodes:
            place = {"status": "completed", "project_id": "p", "workflow_id": "w"}
            _insert(db, "nodes", **{**n, "id": n["id"].replace("-", "")}, **place, **when)
            _insert(
                db,
                "execution_cache",
                project_id="p",
                node_id=n["id"].replace("-", ""),
                hash=n["payload"]["exec_hash"],
                **when,
            )
        _insert(
            db,
            "workflow_snapshots",
            id="s",
            workflow_id="w",
            version=1,
            snapshot=drawn,
            last_used_at=NOW,
            **when,
        )
        lists = {"nodes": drawn, "inputs": [], "outputs": []}
        _insert(db, "subflow_versions", id="v", project_id="p", number=1, note="", **lists, **when)

    _migrate(url, command.upgrade, "head")
    with sqlite3.connect(file) as db:
        found, snapshot, inside, cached = _read(db)
    loaded, halves, fitted = (found[i.replace("-", "")] for i in (load, split, fit))
    assert halves["in_ports"] == {"X": f"{load}:X", "y": f"{load}:y"}
    # What leads nowhere is left alone.
    expected = {"X": f"{split}:x_train", "y": f"{split}:y_train", "Model": "gone:0:0"}
    assert fitted["in_ports"] == expected
    for entries in (snapshot, inside):
        assert [e["in_ports"] for e in entries] == [{}, halves["in_ports"], expected]
        assert not any("out_ports" in e for e in entries)

    for node_id, node in ((load, loaded), (split, halves)):
        assert node["exec_hash"] == _hash(node["node_name"], node_id, node["exec_inputs"])
        assert node["exec_inputs"]["in_ports"] == node["in_ports"]
        assert "out_ports" not in node["exec_inputs"]
        assert node["exec_hash"] in cached
    assert halves["exec_inputs"]["parents"] == {load: loaded["exec_hash"]}

    _migrate(url, command.downgrade, BEFORE)
    with sqlite3.connect(file) as db:
        nodes, _, _, _ = _read(db)
    # Back at the first position that gives the same value.
    assert nodes[split.replace("-", "")]["in_ports"] == {"X": f"{load}:0:0", "y": f"{load}:0:1"}
