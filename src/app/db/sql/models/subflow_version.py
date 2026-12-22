"""A published version of a subflow."""

from sqlalchemy import Column, ForeignKey, Integer, Text, UniqueConstraint

from app.core.ids import new_id
from app.db.sql.column_types import IdType, JsonB

from .base import SQLAlchemyBase, TimestampMixin


class SubflowVersion(SQLAlchemyBase, TimestampMixin):
    """A subflow as it was when the user published it. It never changes.

    The subflow itself is a project of kind ``"subflow"`` with one workflow, so it is edited, run
    and kept like any other.  What a version holds is described in ``services/subflows.py``.
    """

    __tablename__ = "subflow_versions"
    __table_args__ = (UniqueConstraint("project_id", "number", name="uq_subflow_versions_number"),)

    id = Column(IdType, primary_key=True, default=new_id)
    project_id = Column(
        IdType, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    number = Column(Integer, nullable=False)
    note = Column(Text, nullable=False, default="")
    nodes = Column(JsonB, nullable=False)
    inputs = Column(JsonB, nullable=False)
    outputs = Column(JsonB, nullable=False)
