"""Inference flows."""

from sqlalchemy import func, select

from app.core.catalog import REQUEST, RESPONSE, title
from app.core.ids import new_id
from app.db.sql.models.endpoint import Endpoint
from app.db.sql.models.inference_version import InferenceVersion
from app.db.sql.models.node import Node
from app.db.sql.models.project import Project
from app.db.sql.models.workflow import Workflow

from .base import BaseRepository


class InferenceRepository(BaseRepository[Project]):
    model = Project

    async def flows(self, user_id: str) -> list[tuple[Project, int | None, bool | None]]:
        """Newest first, each with the number of its latest version and whether its endpoint is on."""
        async with self.session_factory() as session:
            latest = (
                select(func.max(InferenceVersion.number))
                .where(InferenceVersion.project_id == Project.id)
                .scalar_subquery()
            )
            mine = (
                select(Project, latest, Endpoint.running)
                .outerjoin(Endpoint, Endpoint.project_id == Project.id)
                .where(Project.user_id == user_id, Project.kind == "inference")
            )
            return [tuple(row) for row in await session.execute(mine.order_by(Project.id.desc()))]

    async def versions(self, flow_id: str) -> list[InferenceVersion]:
        """Newest first."""
        async with self.session_factory() as session:
            mine = select(InferenceVersion).where(InferenceVersion.project_id == flow_id)
            return list(await session.scalars(mine.order_by(InferenceVersion.number.desc())))

    async def delete_version(self, version: InferenceVersion) -> None:
        """Its number is not used again."""
        async with self.session_factory() as session:
            flow = await session.get(Project, version.project_id)
            flow.deleted_version = max(flow.deleted_version, version.number)
            await session.delete(version)
            await session.commit()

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
