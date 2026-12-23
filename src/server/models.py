"""Accounts and their tokens. These tables are only in the server's database."""

from sqlalchemy import Boolean, Column, ForeignKey, Integer, String
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.sql import func

from app.db.sql.column_types import IdType, UtcDateTime
from app.db.sql.models import User


class ServerBase(DeclarativeBase):
    """Apart from the app's tables, so that neither side's migrations touch the other's."""


class Account(ServerBase):
    """How the user with the same id signs in."""

    __tablename__ = "accounts"

    id = Column(IdType, ForeignKey(User.id, ondelete="CASCADE"), primary_key=True)
    email = Column(String(255), unique=True, nullable=False, index=True)
    hashed_password = Column(String(255), nullable=False)
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(UtcDateTime, server_default=func.now(), nullable=False)


class RefreshToken(ServerBase):
    """Opaque refresh token, stored so that it can be revoked."""

    __tablename__ = "refresh_tokens"

    id = Column(Integer, primary_key=True, autoincrement=True)
    token = Column(String(512), unique=True, nullable=False, index=True)
    account_id = Column(IdType, ForeignKey(Account.id, ondelete="CASCADE"), nullable=False)
    expires_at = Column(UtcDateTime, nullable=False)
    revoked = Column(Boolean, nullable=False, default=False)
    created_at = Column(UtcDateTime, server_default=func.now(), nullable=False)
