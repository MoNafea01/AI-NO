"""Auth endpoints — register, login, refresh, logout."""

import logging
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.auth import get_current_user
from app.core.config import settings
from app.core.ids import Id

from .accounts import AccountRepository
from .models import Account, RefreshToken
from .schemas import (
    AccountOut,
    ChangePassword,
    ChangeRecovery,
    Name,
    RecoveryQuestion,
    RecoveryRequest,
    RefreshRequest,
    RegisterRequest,
    RegisterResponse,
    ResetPasswordRequest,
    TokenPairResponse,
)
from .security import (
    create_access_token,
    hash_answer,
    hash_password,
    limiter,
    verify_answer,
    verify_password,
)

logger = logging.getLogger(__name__)

auth_router = APIRouter(prefix="/auth", tags=["auth"])


def _limit(name: str):
    return Depends(limiter.per_minute(name, 10))


def _get_account_repo(request: Request) -> AccountRepository:
    return AccountRepository(request.app.state.db_client)


def _get_session_factory(request: Request) -> async_sessionmaker[AsyncSession]:
    return request.app.state.db_client


async def _create_refresh_token(
    sf: async_sessionmaker[AsyncSession],
    account_id: Id,
) -> str:
    token_str = secrets.token_urlsafe(64)
    expires_at = datetime.now(timezone.utc) + timedelta(
        days=settings.refresh_token_expire_days,
    )
    async with sf() as session:
        # Those of other devices stay: signing in on one does not sign out the rest.
        await session.execute(
            delete(RefreshToken).where(
                RefreshToken.account_id == account_id,
                RefreshToken.expires_at < datetime.now(timezone.utc),
            )
        )

        session.add(
            RefreshToken(
                token=token_str,
                account_id=account_id,
                expires_at=expires_at,
            )
        )
        await session.commit()
    return token_str


async def _tokens(sf: async_sessionmaker[AsyncSession], account: Account) -> TokenPairResponse:
    return TokenPairResponse(
        access_token=create_access_token(data={"sub": account.email, "user_id": account.id}),
        refresh_token=await _create_refresh_token(sf, account.id),
        first_name=account.first_name,
        last_name=account.last_name,
    )


async def _revoke_refresh_token(
    sf: async_sessionmaker[AsyncSession],
    token_str: str,
) -> None:
    async with sf() as session:
        result = await session.execute(select(RefreshToken).where(RefreshToken.token == token_str))
        rt = result.scalar_one_or_none()
        if rt:
            rt.revoked = True
            await session.commit()


async def _validate_refresh_token(
    sf: async_sessionmaker[AsyncSession],
    token_str: str,
) -> str:
    async with sf() as session:
        result = await session.execute(select(RefreshToken).where(RefreshToken.token == token_str))
        rt = result.scalar_one_or_none()
        if not rt:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid refresh token",
            )
        if rt.revoked:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Refresh token has been revoked",
            )
        if rt.expires_at.replace(tzinfo=timezone.utc) < datetime.now(timezone.utc):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Refresh token has expired",
            )
        return rt.account_id


# ── Routes ───────────────────────────────────────────────────


@auth_router.post(
    "/register", response_model=RegisterResponse, status_code=201, dependencies=[_limit("register")]
)
async def register(body: RegisterRequest, request: Request):
    """Register a new user account."""
    repo = _get_account_repo(request)

    existing = await repo.get_by_email(body.email)
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A user with this email already exists",
        )

    account = await repo.create(
        email=body.email,
        first_name=body.first_name,
        last_name=body.last_name or None,
        hashed_password=hash_password(body.password),
        recovery_question=body.recovery_question,
        hashed_answer=hash_answer(body.recovery_answer),
    )
    return RegisterResponse(id=account.id, email=account.email)


@auth_router.post("/login", response_model=TokenPairResponse, dependencies=[_limit("login")])
async def login(request: Request, form_data: OAuth2PasswordRequestForm = Depends()):
    """Authenticate and return an access + refresh token pair."""
    repo = _get_account_repo(request)

    account = await repo.get_by_email(form_data.username)
    if not account or not verify_password(form_data.password, account.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not account.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is deactivated",
        )

    return await _tokens(_get_session_factory(request), account)


@auth_router.post("/refresh", response_model=TokenPairResponse, dependencies=[_limit("refresh")])
async def refresh(body: RefreshRequest, request: Request):
    """Exchange a valid refresh token for a new token pair (rotation)."""
    sf = _get_session_factory(request)
    account_id = await _validate_refresh_token(sf, body.refresh_token)

    await _revoke_refresh_token(sf, body.refresh_token)

    repo = _get_account_repo(request)
    account = await repo.get_by_id(account_id)
    if not account or not account.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found or deactivated",
        )

    return await _tokens(sf, account)


@auth_router.get("/me", response_model=AccountOut)
async def get_me(request: Request, user: dict = Depends(get_current_user)):
    return await _get_account_repo(request).get_by_id(user["id"])


@auth_router.put("/me", response_model=AccountOut)
async def put_me(body: Name, request: Request, user: dict = Depends(get_current_user)):
    """Change what the owner of the account is called."""
    names = {"first_name": body.first_name, "last_name": body.last_name or None}
    return await _get_account_repo(request).update(user["id"], **names)


async def _prove(request: Request, user: dict, password: str) -> Account:
    """Being signed in is not enough: somebody else may be at this computer.

    403, as a 401 makes the page renew its session.
    """
    account = await _get_account_repo(request).get_by_id(user["id"])
    if not verify_password(password, account.hashed_password):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This is not your current password")
    return account


@auth_router.put("/password", response_model=TokenPairResponse, dependencies=[_limit("password")])
async def change_password(
    body: ChangePassword, request: Request, user: dict = Depends(get_current_user)
):
    """Signs out every device but this one, which goes on with the tokens in the answer."""
    account = await _prove(request, user, body.current_password)
    await _get_account_repo(request).set_password(account.id, hash_password(body.password))
    return await _tokens(_get_session_factory(request), account)


@auth_router.put("/recovery", status_code=204, dependencies=[_limit("password")])
async def change_recovery(
    body: ChangeRecovery, request: Request, user: dict = Depends(get_current_user)
):
    """Choose another question for a forgotten password."""
    account = await _prove(request, user, body.current_password)
    await _get_account_repo(request).update(
        account.id,
        recovery_question=body.recovery_question,
        hashed_answer=hash_answer(body.recovery_answer),
        wrong_answers=0,
        recovery_blocked_until=None,
    )


@auth_router.post("/logout", status_code=204)
async def logout(body: RefreshRequest, request: Request):
    """Revoke a refresh token (server-side logout)."""
    sf = _get_session_factory(request)
    await _revoke_refresh_token(sf, body.refresh_token)


@auth_router.post(
    "/recovery/question", response_model=RecoveryQuestion, dependencies=[_limit("question")]
)
async def recovery_question(body: RecoveryRequest, request: Request):
    """The question that the owner of this account chose."""
    account = await _get_account_repo(request).get_by_email(body.email)
    if not account or not account.recovery_question:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "There is no account with this email that has a question"
        )
    return RecoveryQuestion(question=account.recovery_question)


@auth_router.post("/recovery/reset", status_code=204, dependencies=[_limit("answer")])
async def reset_password(body: ResetPasswordRequest, request: Request):
    """Choose a new password by answering the question. Signs out every device."""
    right = await _get_account_repo(request).answer_recovery(
        body.email, lambda hashed: verify_answer(body.answer, hashed), hash_password(body.password)
    )
    if right is None:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "Too many wrong answers. Try again in an hour"
        )
    if not right:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "This is not the right answer")
