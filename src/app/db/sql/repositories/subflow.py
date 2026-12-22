"""Subflows and their published versions."""

from sqlalchemy import func, select

from app.core.ids import new_id
from app.db.sql.models.node import Node
from app.db.sql.models.project import Project
from app.db.sql.models.subflow_version import SubflowVersion
from app.db.sql.models.workflow import Workflow

from .base import BaseRepository


class SubflowRepository(BaseRepository[SubflowVersion]):
    model = SubflowVersion

    async def create_subflow(self, user_id: str, name: str, description: str) -> Project:
        """A subflow with one input and one output to start from."""
        async with self.session_factory() as session:
            subflow = Project(
                id=new_id(), user_id=user_id, name=name, description=description, kind="subflow"
            )
            workflow = Workflow(id=new_id(), project_id=subflow.id, name="Subflow")
            session.add(subflow)
            await session.flush()
            session.add(workflow)
            await session.flush()
            for node_name, title, x in (
                ("subflow_input", "Input 1", 0),
                ("subflow_output", "Output 1", 640),
            ):
                session.add(
                    Node(
                        node_name=node_name,
                        project_id=subflow.id,
                        workflow_id=workflow.id,
                        params={},
                        gui_meta={"displayed_name": title, "location_x": x, "location_y": 0},
                    )
                )
            await session.commit()
            await session.refresh(subflow)
            return subflow

    async def subflows(self, user_id: str) -> list[tuple[Project, SubflowVersion | None]]:
        """The user's subflows, newest first, each with its latest version."""
        async with self.session_factory() as session:
            latest = (
                select(SubflowVersion.project_id, func.max(SubflowVersion.number).label("number"))
                .group_by(SubflowVersion.project_id)
                .subquery()
            )
            rows = await session.execute(
                select(Project, SubflowVersion)
                .outerjoin(latest, latest.c.project_id == Project.id)
                .outerjoin(
                    SubflowVersion,
                    (SubflowVersion.project_id == Project.id)
                    & (SubflowVersion.number == latest.c.number),
                )
                .where(Project.user_id == user_id, Project.kind == "subflow")
                .order_by(Project.id.desc())
            )
            return [(subflow, version) for subflow, version in rows]

    async def versions(self, project_id: str) -> list[SubflowVersion]:
        """Newest first."""
        async with self.session_factory() as session:
            rows = await session.execute(
                select(SubflowVersion)
                .where(SubflowVersion.project_id == project_id)
                .order_by(SubflowVersion.number.desc())
            )
            return list(rows.scalars().all())

    async def delete_version(self, version: SubflowVersion) -> None:
        async with self.session_factory() as session:
            subflow = await session.get(Project, version.project_id)
            subflow.deleted_version = max(subflow.deleted_version, version.number)
            await session.delete(version)
            await session.commit()
