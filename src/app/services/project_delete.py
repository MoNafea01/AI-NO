"""Deleting projects with everything that belongs to them."""

import asyncio

from app.core.storage import remove_project_files
from app.db.sql.repositories.project import ProjectRepository
from app.services.subflow_update import let_go


async def delete_projects(
    session_factory, user_id: str, project_ids: list[str], keep_saved: str | None = None
) -> list[str]:
    """Returns the ids of those that were there. None of them may be running.

    What was saved in them goes too, unless ``keep_saved`` says where it moves to.
    Raises ``RunningError`` if a place that uses one of them (a subflow) is running.
    """
    from app.engine.repositories import saved

    for project_id in project_ids:  # places that use a subflow keep its nodes
        await let_go(session_factory, project_id, user_id)
    files = await asyncio.to_thread(
        saved.release, user_id, project_ids=project_ids, keep=keep_saved
    )
    deleted = await ProjectRepository(session_factory).delete_owned(project_ids, user_id=user_id)
    await asyncio.to_thread(remove_project_files, deleted)
    await asyncio.to_thread(saved.remove_files, files)
    return deleted
