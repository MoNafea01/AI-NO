"""What an endpoint did in one hour, with one version."""

from sqlalchemy import Column, ForeignKey, Integer, UniqueConstraint

from app.core.ids import new_id
from app.db.sql.column_types import IdType, JsonB, UtcDateTime

from .base import SQLAlchemyBase


class EndpointHour(SQLAlchemyBase):
    """Only numbers, never what was sent. See ``services/inference/monitoring.py``."""

    __tablename__ = "endpoint_hours"
    __table_args__ = (UniqueConstraint("project_id", "hour", "version"),)

    id = Column(IdType, primary_key=True, default=new_id)
    project_id = Column(IdType, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    hour = Column(UtcDateTime, nullable=False)
    version = Column(Integer, nullable=False)  # its number; 0 for requests that none answered
    counts = Column(JsonB, nullable=False)
