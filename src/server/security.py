"""Passwords, access tokens and rate limits."""

import hashlib
import logging
import unicodedata
from datetime import datetime, timedelta, timezone

import bcrypt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address
from starlette.responses import JSONResponse

from app.core.config import settings
from app.core.ids import parse_id

from .accounts import AccountRepository

logger = logging.getLogger(__name__)


# ============== Password Hashing ==============


MAX_PASSWORD_BYTES = 72  # bcrypt cannot hash more


def hash_password(plain: str) -> str:
    """Hash a plaintext password."""
    return bcrypt.hashpw(plain.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    """Verify a plaintext password against its hash."""
    if len(plain.encode("utf-8")) > MAX_PASSWORD_BYTES:
        return False
    return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))


def _plain_answer(answer: str) -> str:
    """The same for "Luna", " luna " and other ways to type it, and short enough for bcrypt."""
    words = unicodedata.normalize("NFKC", answer).casefold().split()
    return hashlib.sha256(" ".join(words).encode("utf-8")).hexdigest()


def hash_answer(answer: str) -> str:
    return hash_password(_plain_answer(answer))


def verify_answer(answer: str, hashed: str) -> bool:
    return verify_password(_plain_answer(answer), hashed)


# ============== Access Tokens ==============

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login")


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
        return jwt.decode(token, settings.secret_key, algorithms=[settings.algorithm])
    except JWTError as e:
        logger.warning("JWT validation failed: %s", e)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
            headers={"WWW-Authenticate": "Bearer"},
        ) from e


async def signed_in_user(request: Request, token: str = Depends(oauth2_scheme)) -> dict:
    """Stands in for the app's ``get_current_user``: whose token this is."""
    account_id = parse_id(verify_token(token).get("user_id"))
    if account_id is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token missing user_id claim",
        )

    account = await AccountRepository(request.app.state.db_client).get_by_id(account_id)
    if not account or not account.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found or deactivated",
        )
    return {"id": account.id}


# ============== Rate Limiting ==============

RATE_LIMIT_RUNS = "30/minute"
RATE_LIMIT_AUTH = "10/minute"

# Keyed by address only: a header the client chooses would let it reset its own limit.
limiter = Limiter(key_func=get_remote_address)


@limiter.limit(RATE_LIMIT_RUNS)
async def limit_runs(request: Request) -> None:
    """Stands in for the app's ``may_start_run``, which lets every run start."""
    if not settings.can_run:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Running is turned off on this server")


def rate_limit_exceeded_handler(request: Request, exc: RateLimitExceeded) -> JSONResponse:
    """Custom handler for rate limit exceeded errors."""
    return JSONResponse(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        content={
            "error": "Rate limit exceeded",
            "detail": str(exc.detail),
            "retry_after": (
                exc.detail.split(" per ")[1] if " per " in str(exc.detail) else "1 minute"
            ),
        },
    )
