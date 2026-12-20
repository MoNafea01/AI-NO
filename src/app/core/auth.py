"""JWT authentication module for AI-NO."""

import logging
from datetime import datetime, timedelta, timezone

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt

from .config import settings
from .ids import parse_id

logger = logging.getLogger(__name__)

# The local edition has no login, so nobody sends a token there.
oauth2_scheme = OAuth2PasswordBearer(
    tokenUrl="/api/v1/auth/login", auto_error=not settings.is_local
)


def create_access_token(data: dict, expires_delta: timedelta | None = None) -> str:
    """Create a JWT access token."""
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + (
        expires_delta or timedelta(minutes=settings.access_token_expire_minutes)
    )
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, settings.secret_key, algorithm=settings.algorithm)


def verify_token(token: str) -> dict:
    """Decode and validate a JWT token. Raises HTTPException on failure."""
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=[settings.algorithm])
        return payload
    except JWTError as e:
        logger.warning("JWT validation failed: %s", e)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
            headers={"WWW-Authenticate": "Bearer"},
        ) from e


async def get_current_user(
    token: str | None = Depends(oauth2_scheme),
    request: Request = None,
) -> dict:
    """FastAPI dependency — decode JWT, look up user in DB, return User dict.

    The local edition has a single user, who is always signed in.
    """
    from app.db.sql.repositories.user import UserRepository

    repo = UserRepository(request.app.state.db_client)
    if settings.is_local:
        from app.services.local_edition import LOCAL_USER_EMAIL

        return _user_dict(await repo.get_by_email(LOCAL_USER_EMAIL))

    payload = verify_token(token)
    user_id = parse_id(payload.get("user_id"))
    if user_id is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token missing user_id claim",
        )

    user = await repo.get_by_id(user_id)
    if not user or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found or deactivated",
        )
    return _user_dict(user)


def _user_dict(user) -> dict:
    return {
        "id": user.id,
        "email": user.email,
        "is_active": user.is_active,
        "is_admin": user.is_admin,
    }
