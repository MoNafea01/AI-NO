"""Workflow models — Workflow (tab), WorkflowRun (execution), WorkflowStep (node step)."""

from sqlalchemy import (
    JSON,
    Column,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import relationship

from app.core.ids import new_id
from app.db.sql.column_types import IdType, JsonB, UtcDateTime

from .base import SQLAlchemyBase, TimestampMixin


class Workflow(SQLAlchemyBase, TimestampMixin):
    """A workflow tab within a project — groups a subset of nodes."""

    __tablename__ = "workflows"

    id = Column(IdType, primary_key=True, default=new_id)
    project_id = Column(
        IdType, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name = Column(String(255), nullable=False, default="Untitled")
    description = Column(Text, nullable=True, default="")
    current_version = Column(Integer, nullable=True, default=None)

    project = relationship("Project", back_populates="workflows")
    nodes = relationship("Node", back_populates="workflow", cascade="all, delete-orphan")
    runs = relationship("WorkflowRun", back_populates="workflow", cascade="all, delete-orphan")
    snapshots = relationship(
        "WorkflowSnapshot", back_populates="workflow", cascade="all, delete-orphan"
    )


class WorkflowRun(SQLAlchemyBase, TimestampMixin):
    """A single execution run of a workflow."""

    __tablename__ = "workflow_runs"

    id = Column(IdType, primary_key=True, default=new_id)
    workflow_id = Column(
        IdType, ForeignKey("workflows.id", ondelete="CASCADE"), nullable=False, index=True
    )
    status = Column(String(32), nullable=False, default="pending")
    # pending | running | completed | completed_with_errors | failed | cancelling | cancelled
    changed_node_ids = Column(JSON, default=list)
    # Every node of the flows it runs, see ``dag.flows_to_run``. They cannot be edited meanwhile.
    node_ids = Column(JSON, default=list)
    to_run = Column(Integer, nullable=True)  # how many of them; known once it has started
    started_at = Column(UtcDateTime, nullable=True)
    finished_at = Column(UtcDateTime, nullable=True)
    result = Column(JsonB, nullable=True)
    error = Column(Text, nullable=True)

    workflow = relationship("Workflow", back_populates="runs")
    steps = relationship("WorkflowStep", back_populates="run", cascade="all, delete-orphan")


class WorkflowStep(SQLAlchemyBase, TimestampMixin):
    """A single node execution step within a workflow run."""

    __tablename__ = "workflow_steps"

    id = Column(IdType, primary_key=True, default=new_id)
    run_id = Column(
        IdType, ForeignKey("workflow_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    node_id = Column(IdType, nullable=False)
    node_type = Column(String(255), nullable=True)
    status = Column(String(32), nullable=False, default="pending")
    # pending | running | completed | failed | skipped | cancelled
    # Both empty if there was nothing to do: it was skipped, or its last result was reused.
    started_at = Column(UtcDateTime, nullable=True)
    finished_at = Column(UtcDateTime, nullable=True)
    progress = Column(JSON, nullable=True)  # while it runs, see ``engine/progress.py``
    result = Column(JsonB, nullable=True)
    error = Column(Text, nullable=True)

    run = relationship("WorkflowRun", back_populates="steps")
