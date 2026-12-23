"""User SQLAlchemy model."""

from sqlalchemy import JSON, Boolean, Column, String, false
from sqlalchemy.orm import relationship

from app.core.ids import new_id
from app.db.sql.column_types import IdType

from .base import SQLAlchemyBase, TimestampMixin


class User(SQLAlchemyBase, TimestampMixin):
    """Registered user account."""

    __tablename__ = "users"

    id = Column(IdType, primary_key=True, default=new_id)
    email = Column(String(255), unique=True, nullable=False, index=True)
    hashed_password = Column(String(255), nullable=False)
    is_active = Column(Boolean, nullable=False, default=True)
    is_admin = Column(Boolean, nullable=False, default=False, server_default=false())
    # {"appearance": {...}, "updated_at": "..."}: see api/v1/endpoints/preferences.py; "device": compute.py
    preferences = Column(JSON, nullable=True)

    projects = relationship("Project", back_populates="user", cascade="all, delete-orphan")
    refresh_tokens = relationship(
        "RefreshToken", back_populates="user", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<User(id={self.id}, email='{self.email}')>"
