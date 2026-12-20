"""Refresh token SQLAlchemy model — DB-stored for server-side revocation."""

from sqlalchemy import Boolean, Column, ForeignKey, Integer, String
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from app.db.sql.column_types import IdType, UtcDateTime

from .base import SQLAlchemyBase


class RefreshToken(SQLAlchemyBase):
    """Opaque refresh token stored server-side."""

    __tablename__ = "refresh_tokens"

    id = Column(Integer, primary_key=True, autoincrement=True)
    token = Column(String(512), unique=True, nullable=False, index=True)
    user_id = Column(IdType, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    expires_at = Column(UtcDateTime, nullable=False)
    revoked = Column(Boolean, nullable=False, default=False)
    created_at = Column(UtcDateTime, server_default=func.now(), nullable=False)

    user = relationship("User", back_populates="refresh_tokens")

    def __repr__(self) -> str:
        return f"<RefreshToken(id={self.id}, user_id={self.user_id}, revoked={self.revoked})>"
