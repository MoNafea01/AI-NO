"""Project repository."""

from sqlalchemy import delete, select

from app.core import catalog
from app.db.sql.models.deleted_project import DeletedProject
from app.db.sql.models.node import Node
from app.db.sql.models.project import Project

from .base import BaseRepository


class ProjectRepository(BaseRepository[Project]):
    model = Project

    async def get_for_user(self, user_id: str, skip: int = 0, limit: int = 100) -> list[Project]:
        async with self.session_factory() as session:
            result = await session.execute(
                select(Project)
                .where(Project.user_id == user_id, Project.kind == "project")
                .order_by(Project.id)
                .offset(skip)
                .limit(limit)
            )
            return list(result.scalars().all())

    async def get_used(self, user_id: str) -> dict[str, tuple[list[str], list[str]]]:
        """The models and the datasets in the workflows of each project that has any."""
        found: dict[str, tuple[set[str], set[str]]] = {}
        async with self.session_factory() as session:
            rows = await session.execute(
                select(Node.project_id, Node.node_name, Node.params)
                .join(Project, Project.id == Node.project_id)
                .where(
                    Project.user_id == user_id,
                    Project.kind == "project",
                    Node.workflow_id.is_not(None),  # others can be neither seen nor run
                    Node.node_name.in_([*catalog.model_names(), catalog.DATA_LOADER]),
                )
            )
            for project_id, node_name, params in rows:
                models, datasets = found.setdefault(project_id, (set(), set()))
                if node_name != catalog.DATA_LOADER:
                    models.add(catalog.model_names()[node_name])
                elif name := catalog.dataset_of(params or {}):
                    datasets.add(name)
        return {
            project_id: (sorted(models), sorted(datasets, key=str.lower))
            for project_id, (models, datasets) in found.items()
        }

    @staticmethod
    async def _remember(session, ids: list[str], user_id: str) -> None:
        """So that a computer that still has them does not bring them back."""
        for project_id in ids:
            await session.merge(DeletedProject(project_id=project_id, user_id=user_id))

    async def delete(self, id: str, user_id: str) -> bool:
        return bool(await self.delete_owned([id], user_id))

    async def delete_owned(self, ids: list[str], user_id: str) -> list[str]:
        """Delete the given projects the user owns; returns the ids actually deleted."""
        async with self.session_factory() as session:
            result = await session.execute(
                delete(Project)
                .where(Project.id.in_(ids), Project.user_id == user_id)
                .returning(Project.id)
            )
            deleted = list(result.scalars().all())
            await self._remember(session, deleted, user_id)
            await session.commit()
            return deleted

    async def delete_empty_projects(self, user_id: str) -> list[str]:
        """Delete the user's projects without nodes or saved results; returns their ids."""
        async with self.session_factory() as session:
            from app.db.sql.models.saved_node import SavedNode

            kept = select(SavedNode.project_id).where(SavedNode.project_id.is_not(None))
            subq = select(Node.project_id).where(Node.project_id.is_not(None))
            statement = (
                delete(Project)
                .where(
                    Project.user_id == user_id,
                    Project.kind == "project",
                    Project.id.notin_(subq),
                    Project.id.notin_(kept),
                )
                .returning(Project.id)
            )
            result = await session.execute(statement)
            deleted = list(result.scalars().all())
            await self._remember(session, deleted, user_id)
            await session.commit()
            return deleted
