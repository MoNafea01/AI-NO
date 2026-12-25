"""A published version of an inference flow."""

from sqlalchemy import Column, ForeignKey, Integer, Text, UniqueConstraint

from app.core.ids import new_id
from app.db.sql.column_types import IdType, JsonB

from .base import SQLAlchemyBase, TimestampMixin


class InferenceVersion(SQLAlchemyBase, TimestampMixin):
    """An inference flow as it was when the user published it. It never changes.

    It has its own copies of what was trained, in ``core/storage.py::versions_dir``; the ``file`` of
    each Trained node names one.  See ``services/inference/publish.py``.
    """

    __tablename__ = "inference_versions"
    __table_args__ = (
        UniqueConstraint("project_id", "number", name="uq_inference_versions_number"),
    )

    id = Column(IdType, primary_key=True, default=new_id)
    project_id = Column(
        IdType, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    number = Column(Integer, nullable=False)
    note = Column(Text, nullable=False, default="")
    nodes = Column(JsonB, nullable=False)
    # With the examples there were when it was published, see ``services/inference/examples.py``.
    score = Column(JsonB, nullable=True)
