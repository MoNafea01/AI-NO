"""Inference flows."""

from sqlalchemy import select

from app.core.catalog import REQUEST, RESPONSE, title
from app.core.ids import new_id
from app.db.sql.models.node import Node
from app.db.sql.models.project import Project
from app.db.sql.models.workflow import Workflow

from .base import BaseRepository


class InferenceRepository(BaseRepository[Project]):
    model = Project

    async def flows(self, user_id: str) -> list[Project]:
        """Newest first."""
        async with self.session_factory() as session:
            mine = select(Project).where(Project.user_id == user_id, Project.kind == "inference")
            return list(await session.scalars(mine.order_by(Project.id.desc())))

    async def create_flow(self, user_id: str, name: str, description: str) -> Project:
        """A flow with its two ends to start from."""
        async with self.session_factory() as session:
            flow = Project(
                id=new_id(), user_id=user_id, name=name, description=description, kind="inference"
            )
            canvas = Workflow(id=new_id(), project_id=flow.id, name="Inference")
            session.add(flow)
            await session.flush()
            session.add(canvas)
            await session.flush()
            session.add_all(
                Node(
                    node_name=node_name,
                    project_id=flow.id,
                    workflow_id=canvas.id,
                    params={},
                    gui_meta={"displayed_name": title(node_name), "location_x": x, "location_y": 0},
                )
                for node_name, x in ((REQUEST, 0), (RESPONSE, 840))
            )
            await session.commit()
            await session.refresh(flow)
            return flow
