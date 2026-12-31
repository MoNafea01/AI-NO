"""Signing in to the server from the user's own computer (local edition only)."""

import asyncio

from fastapi import APIRouter, HTTPException

from app.services import offline
from app.services.account import AccountError, account_link
from app.services.inference.public import public
from app.services.sync import sync
from app.services.updates import updates

from ...schemas.request import (
    AccountEmail,
    AccountName,
    ChangePassword,
    ChangeRecovery,
    ResetPassword,
    SignIn,
    SignUp,
    WorkOffline,
)
from ...schemas.response import AccountResponse, RecoveryQuestionResponse

account_router = APIRouter(prefix="/account", tags=["account"])


async def _state() -> dict:
    return await asyncio.to_thread(account_link.state)


async def _ask(call, *values):
    try:
        return await asyncio.to_thread(call, *values)
    except AccountError as e:
        raise HTTPException(e.status, str(e)) from None


async def _change(change, *values) -> dict:
    await _ask(change, *values)
    return await _state()


async def _enter(change, *values) -> dict:
    await _ask(change, *values)
    sync.signed_in()
    return await _state()


@account_router.get("/", response_model=AccountResponse)
async def get_account():
    """Who is signed in; nobody means a guest."""
    return await _state()


@account_router.put("/offline", response_model=AccountResponse)
async def work_offline(body: WorkOffline):
    """Leave the server, GitHub and ngrok alone from now on, or no longer."""
    offline.switch(body.on)
    if body.on:
        updates.cancel()
        await public.stop()
    else:
        account_link.back_online()
        sync.signed_in()
        updates.look()
    return await _state()


@account_router.post("/sign-in", response_model=AccountResponse)
async def sign_in(body: SignIn):
    return await _enter(account_link.sign_in, body.email, body.password.get_secret_value())


@account_router.post("/sign-up", response_model=AccountResponse)
async def sign_up(body: SignUp):
    """Create an account, and sign in to it."""
    return await _enter(
        account_link.sign_up,
        body.email,
        body.password.get_secret_value(),
        body.recovery_question,
        body.recovery_answer.get_secret_value(),
        body.first_name,
        body.last_name,
    )


@account_router.put("/name", response_model=AccountResponse)
async def set_name(body: AccountName):
    """Change what the owner of the account is called, on every device."""
    return await _change(account_link.set_name, body.first_name, body.last_name)


@account_router.put("/password", response_model=AccountResponse)
async def change_password(body: ChangePassword):
    """The other devices have to sign in again."""
    return await _change(
        account_link.change_password,
        body.current_password.get_secret_value(),
        body.password.get_secret_value(),
    )


@account_router.put("/recovery", response_model=AccountResponse)
async def change_recovery(body: ChangeRecovery):
    """Choose another question for a forgotten password."""
    return await _change(
        account_link.change_recovery,
        body.current_password.get_secret_value(),
        body.recovery_question,
        body.recovery_answer.get_secret_value(),
    )


@account_router.post("/recovery-question", response_model=RecoveryQuestionResponse)
async def recovery_question(body: AccountEmail):
    """What to answer to choose a new password."""
    return {"question": await _ask(account_link.recovery_question, body.email)}


@account_router.post("/reset-password", response_model=AccountResponse)
async def reset_password(body: ResetPassword):
    """Choose a new password, and sign in with it."""
    return await _enter(
        account_link.reset_password,
        body.email,
        body.answer.get_secret_value(),
        body.password.get_secret_value(),
    )


@account_router.post("/sign-out", response_model=AccountResponse)
async def sign_out():
    return await _change(account_link.sign_out)
