"""Endpoints of inference flows."""

import hashlib
import re
import secrets

from sqlalchemy import func, select

from app.core.config import settings
from app.db.sql.models.endpoint import Endpoint
from app.db.sql.models.inference_version import InferenceVersion
from app.db.sql.models.project import Project

from .base import BaseRepository


class EndpointError(Exception):
    """Why it cannot be done, for the user."""


def _hash(key: str) -> str:
    # The key is long and random, so nothing slower is needed to protect it.
    return hashlib.sha256(key.encode()).hexdigest()


def _new_key() -> str:
    return "aino_" + secrets.token_urlsafe(32)


def _as_name(text: str) -> str:
    """The name of a flow as part of an address; "model" if none of it can be."""
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:50].strip("-") or "model"


class EndpointRepository(BaseRepository[Endpoint]):
    model = Endpoint

    async def of_flow(self, flow_id: str) -> tuple[Endpoint, InferenceVersion | None] | None:
        """With the version it uses."""
        async with self.session_factory() as session:
            found = await session.execute(
                select(Endpoint, InferenceVersion)
                .outerjoin(InferenceVersion, InferenceVersion.id == Endpoint.version_id)
                .where(Endpoint.project_id == flow_id)
            )
            row = found.first()
            return tuple(row) if row else None

    async def running(self) -> dict[str, str]:
        """The flows that answer, each with the version it uses."""
        async with self.session_factory() as session:
            rows = await session.execute(
                select(Endpoint.project_id, Endpoint.version_id).where(
                    Endpoint.running, Endpoint.version_id.is_not(None)
                )
            )
            return {flow_id: version_id for flow_id, version_id in rows}

    async def by_key(self, name: str, key: str) -> Endpoint | None:
        async with self.session_factory() as session:
            mine = select(Endpoint).where(Endpoint.name == name, Endpoint.key_hash == _hash(key))
            return (await session.scalars(mine)).first()

    async def flow_of(self, name: str) -> str | None:
        """None too if several users have one of this name, as nothing tells whose is meant."""
        async with self.session_factory() as session:
            mine = select(Endpoint.project_id).where(Endpoint.name == name).limit(2)
            found = (await session.scalars(mine)).all()
            return found[0] if len(found) == 1 else None

    async def deleted(self, flow_ids: list[str]) -> set[str]:
        """Those of them that are no more."""
        async with self.session_factory() as session:
            there = await session.scalars(select(Project.id).where(Project.id.in_(flow_ids)))
            return set(flow_ids) - set(there)

    async def published(self, flow: Project, version_id: str) -> tuple[Endpoint, str | None]:
        """Use a new version. The first one makes the endpoint, and only then there is a key.

        It is made stopped if the user has as many running as the server allows.
        """
        async with self.session_factory() as session:
            mine = select(Endpoint).where(Endpoint.project_id == flow.id)
            endpoint, key = (await session.scalars(mine)).first(), None
            if endpoint is None:
                wanted = name = _as_name(flow.name)
                number = 1
                while await self._is_taken(session, flow, name):
                    number += 1
                    name = f"{wanted}-{number}"
                key = _new_key()
                endpoint = Endpoint(
                    project_id=flow.id,
                    name=name,
                    key_hash=_hash(key),
                    running=not await self._is_full(session, flow),
                )
                session.add(endpoint)
            endpoint.version_id = version_id
            await session.commit()
            return endpoint, key

    async def change(
        self,
        flow: Project,
        name: str | None = None,
        running: bool | None = None,
        version: int | None = None,
    ) -> None:
        async with self.session_factory() as session:
            endpoint = await self._get(session, flow.id)
            if name is not None and name != endpoint.name:
                if await self._is_taken(session, flow, name):
                    raise EndpointError(f"Another endpoint is called {name}")
                endpoint.name = name
            if running and not endpoint.running and await self._is_full(session, flow):
                raise EndpointError(
                    f"This server keeps at most {settings.ENDPOINTS_PER_USER} endpoints of a user "
                    "running. Stop another one first"
                )
            if running is not None:
                endpoint.running = running
            if version is not None:
                wanted = select(InferenceVersion.id).where(
                    InferenceVersion.project_id == flow.id, InferenceVersion.number == version
                )
                endpoint.version_id = (await session.scalars(wanted)).first()
                if endpoint.version_id is None:
                    raise EndpointError(f"There is no version {version}")
            if endpoint.running and endpoint.version_id is None:
                newest = (
                    select(InferenceVersion.id)
                    .where(InferenceVersion.project_id == flow.id)
                    .order_by(InferenceVersion.number.desc())
                )
                endpoint.version_id = (await session.scalars(newest)).first()
                if endpoint.version_id is None:
                    raise EndpointError("Publish a version first")
            await session.commit()

    async def new_key(self, flow_id: str) -> str:
        """The one before stops working."""
        async with self.session_factory() as session:
            endpoint, key = await self._get(session, flow_id), _new_key()
            endpoint.key_hash = _hash(key)
            await session.commit()
            return key

    @staticmethod
    async def _get(session, flow_id: str) -> Endpoint:
        mine = select(Endpoint).where(Endpoint.project_id == flow_id)
        endpoint = (await session.scalars(mine)).first()
        if endpoint is None:
            raise EndpointError("Publish a version first")
        return endpoint

    @staticmethod
    async def _is_full(session, flow: Project) -> bool:
        """Whether the user can have no other endpoint running."""
        if settings.ENDPOINTS_PER_USER is None:
            return False
        others = (
            select(func.count())
            .select_from(Endpoint)
            .join(Project, Project.id == Endpoint.project_id)
            .where(Project.user_id == flow.user_id, Endpoint.running, Project.id != flow.id)
        )
        return await session.scalar(others) >= settings.ENDPOINTS_PER_USER

    @staticmethod
    async def _is_taken(session, flow: Project, name: str) -> bool:
        """Names are only unique for a user; the key says whose endpoint it is."""
        others = (
            select(func.count())
            .select_from(Endpoint)
            .join(Project, Project.id == Endpoint.project_id)
            .where(Project.user_id == flow.user_id, Endpoint.name == name, Project.id != flow.id)
        )
        return bool(await session.scalar(others))
