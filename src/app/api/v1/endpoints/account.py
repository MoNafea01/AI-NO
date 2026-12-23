"""Signing in to the server from the user's own computer (local edition only)."""

import asyncio

from fastapi import APIRouter, HTTPException

from app.services.account import AccountError, account_link

from ...schemas.request import SignIn
from ...schemas.response import AccountResponse

account_router = APIRouter(prefix="/account", tags=["account"])


async def _state() -> dict:
    return await asyncio.to_thread(account_link.state)


async def _change(change, *values) -> dict:
    try:
        await asyncio.to_thread(change, *values)
    except AccountError as e:
        raise HTTPException(e.status, str(e)) from None
    return await _state()


@account_router.get("/", response_model=AccountResponse)
async def get_account():
    """Who is signed in; nobody means a guest."""
    return await _state()


@account_router.post("/sign-in", response_model=AccountResponse)
async def sign_in(body: SignIn):
    return await _change(account_link.sign_in, body.email, body.password.get_secret_value())


@account_router.post("/sign-up", response_model=AccountResponse)
async def sign_up(body: SignIn):
    """Create an account, and sign in to it."""
    return await _change(account_link.sign_up, body.email, body.password.get_secret_value())


@account_router.post("/sign-out", response_model=AccountResponse)
async def sign_out():
    return await _change(account_link.sign_out)
