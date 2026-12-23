"""Accounts and their tokens. These tables are only in the server's database."""

from sqlalchemy import Boolean, Column, ForeignKey, Integer, String
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.sql import func

from app.db.sql.column_types import IdType, UtcDateTime
from app.db.sql.models import Project, User


class ServerBase(DeclarativeBase):
    """Apart from the app's tables, so that neither side's migrations touch the other's."""


class Account(ServerBase):
    """How the user with the same id signs in."""

    __tablename__ = "accounts"

    id = Column(IdType, ForeignKey(User.id, ondelete="CASCADE"), primary_key=True)
    email = Column(String(255), unique=True, nullable=False, index=True)
    hashed_password = Column(String(255), nullable=False)
    # Empty in accounts from before it was asked; the page then asks.
    first_name = Column(String(50))
    last_name = Column(String(50))
    # The user's own question, and its answer, to choose a new password without an email.
    recovery_question = Column(String(200))
    hashed_answer = Column(String(255))
    wrong_answers = Column(Integer, nullable=False, default=0, server_default="0")
    recovery_blocked_until = Column(UtcDateTime)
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


class RateLimit(ServerBase):
    """How often somebody asked for something in a minute. See ``security.RateLimiter``."""

    __tablename__ = "rate_limits"

    key = Column(String(64), primary_key=True)
    minute = Column(Integer, nullable=False)  # since 1970
    count = Column(Integer, nullable=False)


class WorkerGpu(ServerBase):
    """One row: what the worker can train on. See ``compute.py``."""

    __tablename__ = "worker_gpu"

    id = Column(Integer, primary_key=True, autoincrement=False)
    gpu = Column(String(200))
    reason = Column(String(200))  # why there is none


class ProjectFingerprint(ServerBase):
    """What a project was when it was last read whole. See ``sync.py``."""

    __tablename__ = "project_fingerprints"

    project_id = Column(IdType, ForeignKey(Project.id, ondelete="CASCADE"), primary_key=True)
    stamp = Column(String(32), nullable=False)  # it counts as long as this is the same
    fingerprint = Column(String(64), nullable=False)
