"""The address at which an inference flow answers other programs."""

from sqlalchemy import Boolean, Column, ForeignKey, String

from app.core.ids import new_id
from app.db.sql.column_types import IdType

from .base import SQLAlchemyBase, TimestampMixin


class Endpoint(SQLAlchemyBase, TimestampMixin):
    """Made when an inference flow is first published. See ``services/inference/serving.py``."""

    __tablename__ = "endpoints"

    id = Column(IdType, primary_key=True, default=new_id)
    project_id = Column(
        IdType, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    name = Column(String(60), nullable=False)  # in the address
    key_hash = Column(String(64), nullable=False)  # the key itself is only shown once
    # The one that answers. None if it was deleted while the endpoint was stopped.
    version_id = Column(IdType, ForeignKey("inference_versions.id", ondelete="SET NULL"))
    running = Column(Boolean, nullable=False, default=True)
