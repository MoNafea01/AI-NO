"""Node SQLAlchemy model."""

from sqlalchemy import (
    JSON,
    Column,
    ForeignKey,
    String,
)
from sqlalchemy.orm import relationship

from app.core.ids import new_id
from app.db.sql.column_types import IdType
from app.engine.configs.registry import resolve_node

from .base import SQLAlchemyBase, TimestampMixin


class Node(SQLAlchemyBase, TimestampMixin):
    """A single node in an ML workflow graph."""

    __tablename__ = "nodes"

    id = Column(IdType, primary_key=True, default=new_id)
    node_name = Column(String(255), nullable=False)
    payload = Column(JSON, default=dict)
    params = Column(JSON, default=dict)

    # Foreign key
    project_id = Column(IdType, ForeignKey("projects.id", ondelete="CASCADE"), nullable=True)
    workflow_id = Column(
        IdType,
        ForeignKey("workflows.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    # For a node of a subflow that is used in this workflow: the subflow's frame, and the node of the
    # subflow's version it is a copy of (see services/subflow_use.py)
    parent_id = Column(
        IdType, ForeignKey("nodes.id", ondelete="CASCADE"), nullable=True, index=True
    )
    origin_id = Column(IdType, nullable=True)

    # Graph connections (stored as JSON dicts: {"port_name": "node_id:group_idx:port_idx"})
    out_ports = Column(JSON, default=dict)
    in_ports = Column(JSON, default=dict)

    # Execution status  (pending / running / completed / failed / skipped)
    status = Column(String(20), default="pending", nullable=False)

    # Visual editor metadata
    gui_meta = Column(JSON, default=dict)

    # Relationships
    project = relationship("Project", back_populates="nodes")
    workflow = relationship("Workflow", back_populates="nodes")

    # What kind of node this is follows from its name, so the catalog decides it.
    @property
    def type(self) -> str:
        entry = resolve_node(self.node_name)
        return entry["node_type"] if entry else "general"

    @property
    def task(self) -> str:
        entry = resolve_node(self.node_name)
        return entry["task"] if entry else "general"

    def __repr__(self) -> str:
        return f"<Node(project_id={self.project_id}, id={self.id}, name='{self.node_name}')>"
