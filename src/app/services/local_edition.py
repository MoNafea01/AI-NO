"""What the local edition needs besides the shared code: one implicit user, and
protection that does not depend on signing in."""

from urllib.parse import urlsplit

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from app.core.config import settings
from app.db.sql.repositories.user import UserRepository
from app.services.sync import sync

PREDICT = "/api/v1/predict/"

_LOOPBACK = {"localhost", "127.0.0.1", "::1"}


async def prepare_local_content(session_factory) -> None:
    """Create the single user."""
    users = UserRepository(session_factory)
    if not await users.only_one():
        await users.create()


class LocalOnlyMiddleware(BaseHTTPMiddleware):
    """Keep other websites out of an API that has no login.

    Listening on 127.0.0.1 stops other computers, and the check of the sender does so when
    somebody makes it listen on another address.  Any page open in the user's browser could
    still send requests here.  The ``Host`` check defeats DNS rebinding and the ``Origin``
    check defeats cross-site requests.
    """

    async def dispatch(self, request, call_next):
        host = urlsplit(f"//{request.headers.get('host', '')}").hostname
        origin = request.headers.get("origin")
        allowed = {f"{request.url.scheme}://{request.headers.get('host')}", *settings.cors_origins}
        sender = request.client.host if request.client else ""
        if {host, sender} - _LOOPBACK or (origin and origin not in allowed):
            return JSONResponse({"detail": "Only available on this computer"}, status_code=403)
        response = await call_next(request)
        changes = request.method not in ("GET", "HEAD", "OPTIONS")
        if changes and not request.url.path.startswith(PREDICT):
            sync.nudge()  # something may have been edited
        return response
