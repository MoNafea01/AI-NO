"""A Saver has one input for any result, and a Loader one output.

They had two each, "Node" and "Data", of which one was used.

Revision ID: e9f0a1b2c3d4
Revises: d8e9f0a1b2c3
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from app.services.projects.one_port import is_old_loader, one_port

revision = "e9f0a1b2c3d4"
down_revision = "d8e9f0a1b2c3"
branch_labels = None
depends_on = None

_ID = sa.Uuid(as_uuid=False)
_JSONB = postgresql.JSONB().with_variant(sa.JSON(), "sqlite")
_NODES = sa.table(
    "nodes",
    sa.column("id", _ID),
    sa.column("workflow_id", _ID),
    sa.column("node_name", sa.String),
    sa.column("params", sa.JSON),
    sa.column("in_ports", sa.JSON),
    sa.column("gui_meta", sa.JSON),
    sa.column("payload", sa.JSON),
    sa.column("updated_at", sa.DateTime(timezone=True)),
)
_CACHE = sa.table("execution_cache", sa.column("node_id", _ID))


def _drawings(connection, table: str, column: str) -> None:
    """Of the versions of subflows, and of History."""
    rows = sa.table(
        table,
        sa.column("id", _ID),
        sa.column(column, _JSONB),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    for (row_id,) in connection.execute(sa.select(rows.c.id)).all():
        one = rows.c.id == row_id
        nodes = connection.execute(sa.select(rows.c[column]).where(one)).scalar() or []
        if new := one_port(nodes):
            nodes = [{**n, **new.get(n.get("id"), {})} for n in nodes]
            values = {column: nodes, "updated_at": sa.func.now()}
            connection.execute(rows.update().where(one).values(values))


def upgrade() -> None:
    connection = op.get_bind()
    ours = _NODES.c.node_name.in_(("node_saver", "node_loader"))
    workflows = connection.execute(sa.select(_NODES.c.workflow_id).where(ours).distinct())
    for workflow_id in workflows.scalars().all():
        found = connection.execute(sa.select(_NODES).where(_NODES.c.workflow_id == workflow_id))
        nodes = [dict(row) for row in found.mappings().all()]
        new = one_port(nodes)
        for node in nodes:
            values = new.get(node["id"], {})
            columns = (node["payload"] or {}).get("columns") or {}
            if is_old_loader(node) and "data" in columns:
                payload = {**node["payload"], "columns": {"result": columns["data"]}}
                values = {**values, "payload": payload}
            if values:
                one = _NODES.c.id == node["id"]
                values = {**values, "updated_at": sa.func.now()}
                connection.execute(_NODES.update().where(one).values(values))
    # What a Loader gave is kept under the name of its output.
    loaders = sa.select(_NODES.c.id).where(_NODES.c.node_name == "node_loader")
    connection.execute(_CACHE.delete().where(_CACHE.c.node_id.in_(loaders)))
    _drawings(connection, "subflow_versions", "nodes")
    _drawings(connection, "workflow_snapshots", "snapshot")


def downgrade() -> None:
    raise NotImplementedError("Which of its two ports a node used is gone")
