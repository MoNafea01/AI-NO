"""What the local edition needs besides the shared code: one implicit user, and
protection that does not depend on signing in."""

import json
from urllib.parse import urlsplit

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from app.api.v1.endpoints.components import _resolve_catalog_path
from app.core.config import settings
from app.db.sql.repositories.component import ComponentRepository
from app.db.sql.repositories.user import UserRepository

LOCAL_USER_EMAIL = "local@localhost"
_LOOPBACK = {"localhost", "127.0.0.1", "::1"}


async def prepare_local_content(session_factory) -> None:
    """Create the single user and bring the node catalog up to date."""
    users = UserRepository(session_factory)
    if not await users.get_by_email(LOCAL_USER_EMAIL):
        # Not a valid hash, so no password ever matches it.
        await users.create(email=LOCAL_USER_EMAIL, hashed_password="!", is_admin=True)
    catalog = json.loads(_resolve_catalog_path().read_text(encoding="utf-8"))
    await ComponentRepository(session_factory).sync_components_catalog(catalog)


class LocalOnlyMiddleware(BaseHTTPMiddleware):
    """Keep other websites out of an API that has no login.

    Listening on 127.0.0.1 stops other computers, but any page open in the user's
    browser could still send requests here.  The ``Host`` check defeats DNS
    rebinding and the ``Origin`` check defeats cross-site requests.
    """

    async def dispatch(self, request, call_next):
        host = urlsplit(f"//{request.headers.get('host', '')}").hostname
        origin = request.headers.get("origin")
        allowed = {f"{request.url.scheme}://{request.headers.get('host')}", *settings.cors_origins}
        if host not in _LOOPBACK or (origin and origin not in allowed):
            return JSONResponse({"detail": "Only available on this computer"}, status_code=403)
        return await call_next(request)
