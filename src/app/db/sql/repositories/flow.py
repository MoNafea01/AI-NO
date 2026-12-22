"""Flows and their published versions."""

from sqlalchemy import func, select

from app.core.ids import new_id
from app.db.sql.models.flow_version import FlowVersion
from app.db.sql.models.node import Node
from app.db.sql.models.project import Project
from app.db.sql.models.workflow import Workflow

from .base import BaseRepository


class FlowRepository(BaseRepository[FlowVersion]):
    model = FlowVersion

    async def create_flow(self, user_id: str, name: str, description: str) -> Project:
        """A flow with one input and one output to start from."""
        async with self.session_factory() as session:
            flow = Project(
                id=new_id(), user_id=user_id, name=name, description=description, kind="flow"
            )
            workflow = Workflow(id=new_id(), project_id=flow.id, name="Flow")
            session.add(flow)
            await session.flush()
            session.add(workflow)
            await session.flush()
            for node_name, title, x in (
                ("flow_input", "Input 1", 0),
                ("flow_output", "Output 1", 640),
            ):
                session.add(
                    Node(
                        node_name=node_name,
                        project_id=flow.id,
                        workflow_id=workflow.id,
                        params={},
                        gui_meta={"displayed_name": title, "location_x": x, "location_y": 0},
                    )
                )
            await session.commit()
            await session.refresh(flow)
            return flow

    async def flows(self, user_id: str) -> list[tuple[Project, FlowVersion | None]]:
        """The user's flows, newest first, each with its latest version."""
        async with self.session_factory() as session:
            latest = (
                select(FlowVersion.project_id, func.max(FlowVersion.number).label("number"))
                .group_by(FlowVersion.project_id)
                .subquery()
            )
            rows = await session.execute(
                select(Project, FlowVersion)
                .outerjoin(latest, latest.c.project_id == Project.id)
                .outerjoin(
                    FlowVersion,
                    (FlowVersion.project_id == Project.id)
                    & (FlowVersion.number == latest.c.number),
                )
                .where(Project.user_id == user_id, Project.kind == "flow")
                .order_by(Project.id.desc())
            )
            return [(flow, version) for flow, version in rows]

    async def versions(self, project_id: str) -> list[FlowVersion]:
        """Newest first."""
        async with self.session_factory() as session:
            rows = await session.execute(
                select(FlowVersion)
                .where(FlowVersion.project_id == project_id)
                .order_by(FlowVersion.number.desc())
            )
            return list(rows.scalars().all())
