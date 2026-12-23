"""The projects that this computer keeps the same as on the server (local edition)."""

from sqlalchemy import Boolean, Column, String, Text

from app.db.sql.column_types import IdType

from .base import SQLAlchemyBase


class SyncedProject(SQLAlchemyBase):
    """Not tied to the project's row: deleting that one has to be told to the server."""

    __tablename__ = "synced_projects"

    project_id = Column(IdType, primary_key=True)
    account = Column(String(600), primary_key=True)  # who, and on which server
    # False: the user does not want it here, or not kept the same.
    on = Column("is_on", Boolean, nullable=False)
    base = Column(String(64), nullable=True)  # the fingerprint when both sides were last the same
    problem = Column(Text, nullable=True)  # "changed", "deleted", or a sentence for the user
