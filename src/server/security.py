"""Passwords, access tokens and rate limits."""

import hashlib
import hmac
import logging
import time
import unicodedata
from datetime import datetime, timedelta, timezone

import bcrypt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt
from sqlalchemy import case, delete
from sqlalchemy.dialects import postgresql, sqlite

from app.core.config import settings
from app.core.ids import parse_id

from .accounts import AccountRepository
from .models import RateLimit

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


def _caller(request: Request) -> str:
    """Never from a header the caller chooses: it could reset its own limit."""
    if settings.CLIENT_ADDRESS_HEADER:
        return request.headers.get(settings.CLIENT_ADDRESS_HEADER, "")
    return request.client.host if request.client else ""


class RateLimiter:
    """Counts in the database: a server can be several processes, on several computers."""

    enabled = True

    def per_minute(self, name: str, most: int):
        """A dependency that refuses a caller who asks for ``name`` more often than that."""

        async def check(request: Request) -> None:
            if self.enabled and await self._count(request, name) > most:
                raise HTTPException(
                    status.HTTP_429_TOO_MANY_REQUESTS,
                    "Too many tries. Wait a minute and try again",
                    headers={"Retry-After": "60"},
                )

        return check

    async def _count(self, request: Request, name: str) -> int:
        # The address itself is not kept.
        text = f"{name} {_caller(request)}".encode()
        key = hmac.new(settings.secret_key.encode(), text, hashlib.sha256).hexdigest()
        minute = int(time.time() // 60)
        async with request.app.state.db_client() as session:
            dialect = sqlite if session.get_bind().dialect.name == "sqlite" else postgresql
            row = dialect.insert(RateLimit).values(key=key, minute=minute, count=1)
            again = case((RateLimit.minute == minute, RateLimit.count + 1), else_=1)
            count = await session.scalar(
                row.on_conflict_do_update(
                    index_elements=[RateLimit.key], set_={"minute": minute, "count": again}
                ).returning(RateLimit.count)
            )
            if count == 1:
                await session.execute(delete(RateLimit).where(RateLimit.minute < minute - 1))
            await session.commit()
        return count


limiter = RateLimiter()
_limit_runs = limiter.per_minute("runs", 30)


async def limit_runs(request: Request) -> None:
    """Stands in for the app's ``may_start_run``, which lets every run start."""
    await _limit_runs(request)
    if not settings.can_run:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Running is turned off on this server")
