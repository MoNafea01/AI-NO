"""Replace integer ids by UUIDs.

Every account, project, workflow, node, run, step, snapshot and template gets a
new id, in creation order.  References inside JSON columns (connections, snapshots,
templates used by nodes) are rewritten, and the folders named after projects,
templates and accounts are renamed.  The execution cache is cleared: its hashes
depend on ids.  Everyone has to sign in again, since tokens contain the old id.

Revision ID: d9e0f1a2b3c4
Revises: c8d9e0f1a2b3
Create Date: 2026-12-20 20:00:00.000000

"""

import json
import logging
import os
import re
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d9e0f1a2b3c4"
down_revision: str | None = "c8d9e0f1a2b3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

logger = logging.getLogger("alembic.runtime.migration")

TABLES = {
    "users": "id",
    "projects": "id",
    "workflows": "id",
    "nodes": "created_at, id",  # their old ids were random
    "workflow_runs": "id",
    "workflow_steps": "id",
    "workflow_snapshots": "id",
    "node_templates": "id",
}

# (table, column, referenced table, ON DELETE)
REFERENCES = [
    ("projects", "user_id", "users", "CASCADE"),
    ("refresh_tokens", "user_id", "users", "CASCADE"),
    ("node_templates", "user_id", "users", "CASCADE"),
    ("workflows", "project_id", "projects", "CASCADE"),
    ("nodes", "project_id", "projects", "CASCADE"),
    ("nodes", "workflow_id", "workflows", "SET NULL"),
    ("workflow_runs", "workflow_id", "workflows", "CASCADE"),
    ("workflow_snapshots", "workflow_id", "workflows", "CASCADE"),
    ("workflow_steps", "run_id", "workflow_runs", "CASCADE"),
    ("execution_cache", "project_id", "projects", "CASCADE"),
    ("execution_cache", "workflow_id", "workflows", "CASCADE"),
    ("execution_cache", "node_id", "nodes", "CASCADE"),
]


class _Ids:
    """Old id → new id, per table."""

    def __init__(self):
        from app.core.ids import new_id

        self._new_id = new_id
        self.maps: dict[str, dict[int, str]] = {table: {} for table in TABLES}

    def get(self, table: str, old) -> str:
        """Rows that no longer exist get an id too, so references stay consistent."""
        return self.maps[table].setdefault(int(old), "") or self._assign(table, int(old))

    def _assign(self, table: str, old: int) -> str:
        self.maps[table][old] = self._new_id()
        return self.maps[table][old]


def _ports(ids: _Ids, ports):
    if not isinstance(ports, dict):
        return ports
    result = {}
    for name, ref in ports.items():
        node_id, colon, rest = str(ref).partition(":")
        result[name] = ids.get("nodes", node_id) + colon + rest if node_id.isdigit() else ref
    return result


def _params(ids: _Ids, params):
    template = params.get("template_id") if isinstance(params, dict) else None
    if str(template or "").isdigit():
        return {**params, "template_id": ids.get("node_templates", template)}
    return params


def _artifact(ids: _Ids, path):
    """``<artifacts>/<project id>/…`` moves with the project's folder."""
    if not isinstance(path, str):
        return path

    def replace(match):
        return match[1] + ids.get("projects", match[2]) + match[3]

    from app.core.config import settings

    root = re.escape(os.path.basename(os.path.abspath(settings.ARTIFACT_DIR)))
    return re.sub(rf"({root}[\\/])(\d+)([\\/])", replace, path, count=1)


def _result(ids: _Ids, result):
    if not isinstance(result, dict):
        return result
    result = dict(result)
    for key, table in (
        ("node_id", "nodes"),
        ("project_id", "projects"),
        ("workflow_id", "workflows"),
    ):
        if str(result.get(key) or "").isdigit():
            result[key] = ids.get(table, result[key])
    for key in ("in_ports", "out_ports"):
        if key in result:
            result[key] = _ports(ids, result[key])
    if "node_data" in result:
        result["node_data"] = _artifact(ids, result["node_data"])
    if "params" in result:
        result["params"] = _params(ids, result["params"])
    return result


def _snapshot(ids: _Ids, entries):
    if not isinstance(entries, list):
        return entries
    return [
        {
            **entry,
            "id": ids.get("nodes", entry["id"]),
            "in_ports": _ports(ids, entry.get("in_ports")),
            "out_ports": _ports(ids, entry.get("out_ports")),
            "params": _params(ids, entry.get("params")),
        }
        for entry in entries
    ]


def _rewrite(bind, table: str, columns: dict) -> None:
    """Pass each JSON column of each row through a function."""
    names = ", ".join(columns)
    casts = ", ".join(f"{c} = CAST(:{c} AS {kind})" for c, (kind, _) in columns.items())
    rows = bind.execute(sa.text(f"SELECT id, {names} FROM {table}")).mappings().all()
    for row in rows:
        values = {}
        for column, (_, convert) in columns.items():
            value = row[column]
            # A raw query returns JSON columns as text with some drivers.
            value = json.loads(value) if isinstance(value, str) else value
            values[column] = None if value is None else json.dumps(convert(value))
        bind.execute(
            sa.text(f"UPDATE {table} SET {casts} WHERE id = :id"), {"id": row["id"], **values}
        )


def _rename(old: str, new: str) -> None:
    if not os.path.exists(old):
        return
    try:
        os.rename(old, new)
    except OSError as exc:
        logger.warning("Could not rename %s to %s: %s", old, new, exc)


def _rename_files(ids: _Ids) -> None:
    from app.core.config import settings

    artifacts, files = os.path.abspath(settings.ARTIFACT_DIR), settings.FILE_STORAGE_PATH
    for old, new in ids.maps["projects"].items():
        _rename(os.path.join(artifacts, str(old)), os.path.join(artifacts, new))
        _rename(os.path.join(files, "projects", str(old)), os.path.join(files, "projects", new))
    for old, new in ids.maps["node_templates"].items():
        folder = os.path.join(artifacts, "_templates")
        _rename(os.path.join(folder, f"{old}.pkl"), os.path.join(folder, f"{new}.pkl"))
    for old, new in ids.maps["users"].items():
        _rename(os.path.join(artifacts, "_io", str(old)), os.path.join(artifacts, "_io", new))


def upgrade() -> None:
    bind = op.get_bind()
    ids = _Ids()
    for table, order in TABLES.items():
        for (old,) in bind.execute(sa.text(f"SELECT id FROM {table} ORDER BY {order}")):
            ids.get(table, old)

    op.execute("DELETE FROM execution_cache")
    op.execute("DELETE FROM refresh_tokens")

    # 1. JSON columns, while rows can still be addressed by their old id. Reading every
    #    reference first also gives ids to nodes that only snapshots or steps remember.
    _rewrite(
        bind,
        "nodes",
        {
            "in_ports": ("json", lambda v: _ports(ids, v)),
            "out_ports": ("json", lambda v: _ports(ids, v)),
            "params": ("json", lambda v: _params(ids, v)),
            "payload": ("json", lambda v: _result(ids, v)),
        },
    )
    _rewrite(bind, "workflow_snapshots", {"snapshot": ("jsonb", lambda v: _snapshot(ids, v))})
    _rewrite(bind, "workflow_steps", {"result": ("jsonb", lambda v: _result(ids, v))})
    _rewrite(
        bind,
        "workflow_runs",
        {
            "changed_node_ids": ("json", lambda v: [ids.get("nodes", i) for i in v]),
        },
    )
    for (old,) in bind.execute(sa.text("SELECT DISTINCT node_id FROM workflow_steps")).all():
        ids.get("nodes", old)

    # 2. Columns. ALTER … USING accepts a function but not a subquery; altering in place
    #    keeps every index, unique constraint and NOT NULL.
    op.execute(
        "CREATE TEMPORARY TABLE id_map (kind text, old bigint, new uuid, PRIMARY KEY (kind, old))"
    )
    entries = [
        {"kind": table, "old": old, "new": new}
        for table, mapping in ids.maps.items()
        for old, new in mapping.items()
    ]
    if entries:
        insert = sa.text("INSERT INTO id_map VALUES (:kind, :old, CAST(:new AS uuid))")
        insert = insert.bindparams(sa.bindparam("new", type_=sa.Uuid(as_uuid=False)))
        bind.execute(insert, entries)
    op.execute(
        "CREATE FUNCTION pg_temp.new_id(text, bigint) RETURNS uuid LANGUAGE sql AS "
        "'SELECT new FROM pg_temp.id_map WHERE kind = $1 AND old = $2'"
    )

    for table, column, _, _ in REFERENCES:
        op.drop_constraint(f"{table}_{column}_fkey", table, type_="foreignkey")
    for table in TABLES:
        op.execute(f"ALTER TABLE {table} ALTER COLUMN id DROP DEFAULT")
        op.execute(
            f"ALTER TABLE {table} ALTER COLUMN id TYPE uuid USING pg_temp.new_id('{table}', id)"
        )
        op.execute(f"DROP SEQUENCE IF EXISTS {table}_id_seq")
    for table, column, target in [(t, c, r) for t, c, r, _ in REFERENCES] + [
        ("workflow_steps", "node_id", "nodes")  # not a foreign key: history outlives nodes
    ]:
        op.execute(
            f"ALTER TABLE {table} ALTER COLUMN {column} TYPE uuid "
            f"USING pg_temp.new_id('{target}', {column})"
        )
    for table, column, target, on_delete in REFERENCES:
        op.create_foreign_key(
            f"{table}_{column}_fkey", table, target, [column], ["id"], ondelete=on_delete
        )
    op.execute("DROP FUNCTION pg_temp.new_id(text, bigint)")
    op.execute("DROP TABLE id_map")

    _rename_files(ids)


def downgrade() -> None:
    raise NotImplementedError("Integer ids cannot be recovered; restore a backup instead")
