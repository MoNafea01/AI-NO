"""Node template repository (API layer)."""

from app.db.sql.models.node_template import NodeTemplate

from .base import BaseRepository


class NodeTemplateRepository(BaseRepository[NodeTemplate]):
    model = NodeTemplate
