"""Execution cache model — stores hash-keyed results for node re-execution avoidance."""

from sqlalchemy import Column, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import relationship

from app.db.sql.column_types import IdType, JsonB

from .base import SQLAlchemyBase, TimestampMixin


class ExecutionCache(SQLAlchemyBase, TimestampMixin):
    __tablename__ = "execution_cache"
    __table_args__ = (UniqueConstraint("project_id", "hash", name="uq_project_hash"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(IdType, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    workflow_id = Column(
        IdType,
        ForeignKey("workflows.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    node_id = Column(IdType, ForeignKey("nodes.id", ondelete="CASCADE"), nullable=False)
    hash = Column(String(64), nullable=False, index=True)
    result = Column(JsonB, nullable=True)

    project = relationship("Project", back_populates="caches")
