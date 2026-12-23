"""Who a request is from. A user's computer has one user, who is always signed in."""

from fastapi import HTTPException, Request, status

from .config import settings


async def get_current_user(request: Request) -> dict:
    """FastAPI dependency: ``{"id": ...}`` of the user. The server puts its own in place."""
    from app.db.sql.repositories.user import UserRepository

    if not settings.is_local:  # there it is not replaced: let nobody in, rather than everybody
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated")
    user = await UserRepository(request.app.state.db_client).only_one()
    return {"id": user.id}


async def may_start_run() -> None:
    """FastAPI dependency: the server puts one in place that limits the runs."""
