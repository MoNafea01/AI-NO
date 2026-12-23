"""Projects that were deleted, so that another computer does not bring them back."""

from sqlalchemy import Column, ForeignKey
from sqlalchemy.sql import func

from app.db.sql.column_types import IdType, UtcDateTime

from .base import SQLAlchemyBase


class DeletedProject(SQLAlchemyBase):
    __tablename__ = "deleted_projects"

    project_id = Column(IdType, primary_key=True)
    user_id = Column(IdType, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    deleted_at = Column(UtcDateTime, server_default=func.now(), nullable=False)
