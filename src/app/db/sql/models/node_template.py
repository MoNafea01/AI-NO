"""Node template model — a finished node a user saved for reuse."""

from sqlalchemy import JSON, Column, ForeignKey, String, Text, UniqueConstraint

from app.core.ids import new_id
from app.db.sql.column_types import IdType

from .base import SQLAlchemyBase, TimestampMixin


class NodeTemplate(SQLAlchemyBase, TimestampMixin):
    """Belongs to a user, not a project, so it can be reused across projects.

    The node's result is stored next to it on disk, see
    ``engine/repositories/templates.py``.
    """

    __tablename__ = "node_templates"
    __table_args__ = (UniqueConstraint("user_id", "name", name="uq_node_templates_user_name"),)

    id = Column(IdType, primary_key=True, default=new_id)
    user_id = Column(IdType, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(255), nullable=False)
    description = Column(Text, nullable=False, default="")
    node_name = Column(String(255), nullable=False)
    type = Column(String(255), nullable=False)
    params = Column(JSON, nullable=False, default=dict)
