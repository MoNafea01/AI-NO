"""User SQLAlchemy model."""

from sqlalchemy import JSON, Column
from sqlalchemy.orm import relationship

from app.core.ids import new_id
from app.db.sql.column_types import IdType

from .base import SQLAlchemyBase, TimestampMixin


class User(SQLAlchemyBase, TimestampMixin):
    """Owns projects and preferences. How a user signs in is only known to the server."""

    __tablename__ = "users"

    id = Column(IdType, primary_key=True, default=new_id)
    # {"appearance": {...}, "updated_at": "..."}: see api/v1/endpoints/preferences.py; "device": compute.py
    preferences = Column(JSON, nullable=True)

    projects = relationship("Project", back_populates="user", cascade="all, delete-orphan")

    def __repr__(self) -> str:
        return f"<User(id={self.id})>"
