"""Project SQLAlchemy model."""

from sqlalchemy import Column, ForeignKey, String, Text
from sqlalchemy.orm import relationship

from app.core.ids import new_id
from app.db.sql.column_types import IdType

from .base import SQLAlchemyBase, TimestampMixin


class Project(SQLAlchemyBase, TimestampMixin):
    """ML workflow project, or a subflow: see ``SubflowVersion``."""

    __tablename__ = "projects"

    id = Column(IdType, primary_key=True, default=new_id)
    user_id = Column(IdType, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    kind = Column(String(20), nullable=False, default="project", server_default="project")
    name = Column(String(255), nullable=False)
    description = Column(Text, nullable=True, default="")
    model = Column(String(255), nullable=True)
    dataset = Column(String(255), nullable=True)

    # Relationships
    user = relationship("User", back_populates="projects")
    nodes = relationship("Node", back_populates="project", cascade="all, delete-orphan")
    workflows = relationship("Workflow", back_populates="project", cascade="all, delete-orphan")
    caches = relationship("ExecutionCache", back_populates="project", cascade="all, delete-orphan")

    def __repr__(self) -> str:
        return f"<Project(id={self.id}, name='{self.name}')>"
