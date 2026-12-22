"""Flows are called subflows

Revision ID: a8b9c0d1e2f3
Revises: e7f8a9b0c1d2
Create Date: 2026-12-22 22:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "a8b9c0d1e2f3"
down_revision: str | None = "e7f8a9b0c1d2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ID = sa.Uuid(as_uuid=False)
# To read and write ids as they are stored.
_KEY = _ID.with_variant(sa.String(32), "sqlite")
_JSON = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")
_NAMES = {"flow": "subflow", "flow_input": "subflow_input", "flow_output": "subflow_output"}


def _versions(name: str) -> None:
    op.create_table(
        name,
        sa.Column("id", _ID, primary_key=True),
        sa.Column(
            "project_id", _ID, sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column("nodes", _JSON, nullable=False),
        sa.Column("inputs", _JSON, nullable=False),
        sa.Column("outputs", _JSON, nullable=False),
        *(
            sa.Column(n, sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)
            for n in ("created_at", "updated_at")
        ),
        sa.UniqueConstraint("project_id", "number", name=f"uq_{name}_number"),
    )
    op.create_index(f"ix_{name}_project_id", name, ["project_id"])


def _rename(names: dict[str, str]) -> None:
    db = op.get_bind()
    (old, new), *_ = names.items()  # the frame, which is also the kind of project

    def params(node_name: str, given: dict | None) -> dict | None:
        if node_name != old or not given:
            return given
        return {(f"{new}_id" if k == f"{old}_id" else k): v for k, v in given.items()}

    def renamed(entries: list[dict]) -> list[dict]:
        return [
            {
                **e,
                "node_name": names.get(e["node_name"], e["node_name"]),
                "params": params(e["node_name"], e.get("params")),
            }
            for e in entries
        ]

    projects = sa.table("projects", sa.column("kind", sa.String))
    db.execute(projects.update().where(projects.c.kind == old).values(kind=new))

    nodes = sa.table(
        "nodes",
        sa.column("id", _KEY),
        sa.column("node_name", sa.String),
        sa.column("params", sa.JSON),
    )
    for row in db.execute(sa.select(nodes).where(nodes.c.node_name.in_(names))).all():
        db.execute(
            nodes.update()
            .where(nodes.c.id == row.id)
            .values(node_name=names[row.node_name], params=params(row.node_name, row.params))
        )

    snapshots = sa.table("workflow_snapshots", sa.column("id", _KEY), sa.column("snapshot", _JSON))
    for row in db.execute(sa.select(snapshots)).all():
        if any(e["node_name"] in names for e in row.snapshot):
            db.execute(
                snapshots.update()
                .where(snapshots.c.id == row.id)
                .values(snapshot=renamed(row.snapshot))
            )

    _versions(f"{new}_versions")
    meta = sa.MetaData()
    source, target = (
        sa.Table(
            f"{name}_versions",
            meta,
            sa.Column("id", _KEY),
            sa.Column("project_id", _KEY),
            sa.Column("number", sa.Integer),
            sa.Column("note", sa.Text),
            *(sa.Column(n, _JSON) for n in ("nodes", "inputs", "outputs")),
            *(sa.Column(n, sa.DateTime(timezone=True)) for n in ("created_at", "updated_at")),
        )
        for name in (old, new)
    )
    for row in db.execute(sa.select(source)).mappings().all():
        db.execute(target.insert().values({**row, "nodes": renamed(row["nodes"])}))
    op.drop_table(f"{old}_versions")


def upgrade() -> None:
    _rename(_NAMES)


def downgrade() -> None:
    _rename({new: old for old, new in _NAMES.items()})
