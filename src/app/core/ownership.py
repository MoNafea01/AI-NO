"""Object-level authorization dependencies.

Every resource in AI-NO ultimately belongs to a :class:`Project`, which is the
only model carrying ``user_id``.  These dependencies resolve a request's target
resource back to its owning project and confirm it belongs to the caller.

A miss raises **404**, never 403 — the API must not leak whether a project or
node id exists in another account.
"""

from fastapi import Depends, HTTPException, Request, status

from app.core.auth import get_current_user
from app.core.ids import Id


def _user_id(user: dict) -> str:
    uid = user.get("id")
    if not uid:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid user session")
    return uid


async def get_owned_project(request: Request, project_id: Id, user: dict):
    """Return the project iff ``user`` owns it, else raise 404.

    For project ids that arrive in a request *body*; use :func:`require_project`
    when the id is in the path or query string.
    """
    from app.db.sql.repositories.project import ProjectRepository

    repo = ProjectRepository(request.app.state.db_client)
    project = await repo.get_by_id(project_id, user_id=_user_id(user))
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")
    return project


async def require_admin(user: dict = Depends(get_current_user)) -> dict:
    """Allow only administrators — for resources shared by every account."""
    if not user.get("is_admin"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Administrator access required"
        )
    return user


async def require_project(
    request: Request,
    project_id: Id | None = None,
    user: dict = Depends(get_current_user),
):
    """Return the project named by ``project_id`` iff the caller owns it.

    ``project_id`` is taken from the path when the route declares ``{project_id}``,
    otherwise from the query string.  A missing value is a client error (400);
    a value the caller does not own is indistinguishable from "not found" (404).
    """
    if project_id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="project_id is required"
        )
    return await get_owned_project(request, project_id, user)


async def require_node(
    request: Request,
    node_pk: Id,
    user: dict = Depends(get_current_user),
):
    """Return the node named by ``node_pk`` iff the caller owns its project."""
    from app.db.sql.repositories.node import NodeRepository
    from app.db.sql.repositories.project import ProjectRepository

    uid = _user_id(user)

    node_repo = NodeRepository(request.app.state.db_client)
    node = await node_repo.get_by_id(node_pk)
    if not node:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Node not found")

    proj_repo = ProjectRepository(request.app.state.db_client)
    project = await proj_repo.get_by_id(node.project_id, user_id=uid)
    if not project:
        # Node exists but belongs to another account — same response as absent.
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Node not found")
    return node
