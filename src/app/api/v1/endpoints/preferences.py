"""The editor's look, kept with the account.

The browser keeps a copy so the first paint is right; this is the copy that
survives a cleared browser and follows the user to another one.  Whichever copy
was changed last wins, by its ``updated_at``.
"""

import json
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import field_validator

from app.core.auth import get_current_user
from app.db.sql.repositories.user import UserRepository

from ...schemas.base import BaseSchema

preferences_router = APIRouter(prefix="/preferences", tags=["preferences"])

MAX_BYTES = 16 * 1024


class Preferences(BaseSchema):
    appearance: dict[str, Any] = {}
    updated_at: datetime | None = None

    @field_validator("appearance")
    @classmethod
    def _small(cls, value: dict) -> dict:
        if len(json.dumps(value)) > MAX_BYTES:
            raise ValueError(f"Preferences are limited to {MAX_BYTES // 1024} KB")
        return value

    @field_validator("updated_at")
    @classmethod
    def _with_zone(cls, value: datetime | None) -> datetime | None:
        return value.replace(tzinfo=timezone.utc) if value and value.tzinfo is None else value


@preferences_router.get("/", response_model=Preferences)
async def get_preferences(request: Request, user: dict = Depends(get_current_user)):
    """The saved preferences, or empty ones (``updated_at`` null) if none were saved."""
    found = await UserRepository(request.app.state.db_client).get_by_id(user["id"])
    return Preferences(**(found.preferences or {})) if found else Preferences()


@preferences_router.put("/", response_model=Preferences)
async def put_preferences(
    body: Preferences, request: Request, user: dict = Depends(get_current_user)
):
    """Keep ``body`` unless what is saved is newer; returns what is saved now."""
    if body.updated_at is None:
        raise HTTPException(status_code=422, detail="updated_at is required")
    repo = UserRepository(request.app.state.db_client)
    found = await repo.get_by_id(user["id"])
    saved = Preferences(**(found.preferences or {})) if found else Preferences()
    if saved.updated_at and saved.updated_at >= body.updated_at:
        return saved  # this browser was behind: it takes the saved copy instead
    # The same column keeps the device to train on, see compute.py.
    kept = (found.preferences or {}) if found else {}
    await repo.update(user["id"], preferences={**kept, **body.model_dump(mode="json")})
    return body
