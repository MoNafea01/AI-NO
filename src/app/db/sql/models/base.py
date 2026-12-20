"""SQLAlchemy declarative base and mixins."""

from sqlalchemy import Column, func
from sqlalchemy.orm import DeclarativeBase

from app.db.sql.column_types import UtcDateTime


class SQLAlchemyBase(DeclarativeBase):
    """Base class for all SQLAlchemy models."""

    pass


class TimestampMixin:
    """Mixin that adds created_at and updated_at columns."""

    created_at = Column(
        UtcDateTime,
        server_default=func.now(),
        nullable=False,
    )
    updated_at = Column(
        UtcDateTime,
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
