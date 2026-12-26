"""The server edition's web application: ``uvicorn server.main:app``."""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.application import open_database

from .application import create_application


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    async with open_database(app):
        yield


app = create_application(lifespan)
