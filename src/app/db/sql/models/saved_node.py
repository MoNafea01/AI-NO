"""Saved result model — a node's result kept to be used again."""

from sqlalchemy import JSON, Column, ForeignKey, String, Text, func

from app.core.ids import new_id
from app.db.sql.column_types import IdType, UtcDateTime

from .base import SQLAlchemyBase, TimestampMixin


class SavedNode(SQLAlchemyBase, TimestampMixin):
    """Where it can be seen is its level: a workflow, a whole project, or all of the user's.

    ``project_id`` and ``workflow_id`` say so: both set, only the first, or neither.  A
    loader names it by ``id``, so changing the level never breaks one.  The result is on
    disk, see ``engine/repositories/saved.py``.
    """

    __tablename__ = "saved_nodes"

    id = Column(IdType, primary_key=True, default=new_id)
    user_id = Column(IdType, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    project_id = Column(IdType, ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    workflow_id = Column(IdType, ForeignKey("workflows.id", ondelete="CASCADE"), index=True)
    name = Column(String(255), nullable=False)
    description = Column(Text, nullable=False, default="")
    # The node it came from.
    node_name = Column(String(255), nullable=False)
    params = Column(JSON, nullable=False, default=dict)
    kind = Column(String(20), nullable=False, default="model")  # "data" or "model"
    port_type = Column(String(50))  # the exact kind, such as "fitted_model"; null if not known
    # Of several outputs kept together: [{key, name, type}]. A Loader gives them all.
    outputs = Column(JSON)
    # See engine/repositories/formats.py. The names are a table's, null if not known.
    format = Column(String(10), nullable=False, default="joblib", server_default="joblib")
    columns = Column(JSON)
    # Of what was trained: what its data went through first, see engine/lineage.py. Null if not known.
    trained_on = Column(JSON)
    # What its Saver called it: a full path is a file in a folder of the user's own.
    path = Column(Text)
    saver_id = Column(IdType)
    saved_at = Column(UtcDateTime, nullable=False, server_default=func.now())

    @property
    def level(self) -> str:
        return "workflow" if self.workflow_id else "project" if self.project_id else "user"
