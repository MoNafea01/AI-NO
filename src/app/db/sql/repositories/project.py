"""Project repository."""

from sqlalchemy import delete, select

from app.db.sql.models.project import Project

from .base import BaseRepository


class ProjectRepository(BaseRepository[Project]):
    model = Project

    async def get_filtered(
        self,
        user_id: str,
        model_name: str | None = None,
        dataset_name: str | None = None,
        skip: int = 0,
        limit: int = 100,
    ) -> list[Project]:
        async with self.session_factory() as session:
            query = select(Project).where(Project.user_id == user_id, Project.kind == "project")
            if model_name:
                query = query.where(Project.model == model_name)
            if dataset_name:
                query = query.where(Project.dataset == dataset_name)
            result = await session.execute(query.offset(skip).limit(limit))
            return list(result.scalars().all())

    async def delete_owned(self, ids: list[str], user_id: str) -> list[str]:
        """Delete the given projects the user owns; returns the ids actually deleted."""
        async with self.session_factory() as session:
            result = await session.execute(
                delete(Project)
                .where(Project.id.in_(ids), Project.user_id == user_id)
                .returning(Project.id)
            )
            deleted = list(result.scalars().all())
            await session.commit()
            return deleted

    async def delete_empty_projects(self, user_id: str) -> list[str]:
        """Delete the user's projects without nodes or saved nodes; returns their ids."""
        async with self.session_factory() as session:
            from app.db.sql.models.node import Node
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
            await session.commit()
            return deleted

    async def get_distinct_models(self, user_id: str) -> list[str]:
        async with self.session_factory() as session:
            query = (
                select(Project.model)
                .where(Project.user_id == user_id, Project.model.is_not(None), Project.model != "")
                .distinct()
                .order_by(Project.model)
            )
            result = await session.execute(query)
            return list(result.scalars().all())

    async def get_distinct_datasets(self, user_id: str) -> list[str]:
        async with self.session_factory() as session:
            query = (
                select(Project.dataset)
                .where(
                    Project.user_id == user_id, Project.dataset.is_not(None), Project.dataset != ""
                )
                .distinct()
                .order_by(Project.dataset)
            )
            result = await session.execute(query)
            return list(result.scalars().all())
