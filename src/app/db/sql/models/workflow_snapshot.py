"""Workflow snapshot model — stores versioned checkpoints for undo/redo."""

from sqlalchemy import Column, ForeignKey, Integer, String, func
from sqlalchemy.orm import relationship

from app.core.ids import new_id
from app.db.sql.column_types import IdType, JsonB, UtcDateTime

from .base import SQLAlchemyBase, TimestampMixin


class WorkflowSnapshot(SQLAlchemyBase, TimestampMixin):
    __tablename__ = "workflow_snapshots"

    id = Column(IdType, primary_key=True, default=new_id)
    workflow_id = Column(
        IdType,
        ForeignKey("workflows.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    version = Column(Integer, nullable=False)
    snapshot = Column(JsonB, nullable=False)
    label = Column(String(255), nullable=True)
    last_used_at = Column(UtcDateTime, nullable=False, server_default=func.now())

    workflow = relationship("Workflow", back_populates="snapshots")
