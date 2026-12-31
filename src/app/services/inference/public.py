"""A public address for published models that run on the user's own computer.

A second, small application on a port of its own answers predictions of the flows that the user made public, and
nothing else. The tunnel (ngrok) leads only there. AI-NO itself has no login, so a tunnel must never reach it: see
``docs/public-endpoints.md``.
"""

import asyncio
import contextlib
import logging
import re
import socket
import time
from collections import Counter

from app.services import offline
from app.services.credentials import credentials

logger = logging.getLogger(__name__)

HOURS = 8  # then a flow is not public any more, in case the user forgot
MOST_BYTES = 10 * 1024 * 1024
AT_ONCE = 8  # requests for one flow
WRONG_KEY = "The key is wrong, or there is no endpoint of this name"
_ADDRESS = re.compile(r"/api/v1/predict/([a-z0-9-]{1,60})")
_TOKEN = "AI-NO ngrok"
_LOOKS = 5.0  # seconds
_WAIT = 30  # seconds for ngrok


class PublicError(Exception):
    """Why there is no public address, for the user."""


# ── The tunnel ────────────────────────────────────────────────────────

_REFUSED_TOKEN = {"105", "106", "107", "109"}
_IN_USE = {"108", "334"}


def _why(problem: str) -> str:
    """What ngrok said, in our words. Its own can have the token in them, so they go nowhere."""
    code = re.search(r"ERR_NGROK_(\d+)", problem)
    if code is None:
        return "ngrok could not be reached. Check your internet connection"
    if code[1] in _REFUSED_TOKEN:
        return "ngrok refused the token. Copy it again from the ngrok dashboard"
    if code[1] in _IN_USE:
        return "Your ngrok account is used by another tunnel. Close that one first"
    return f"ngrok refused to open the address (ERR_NGROK_{code[1]})"


class NgrokTunnel:
    """From an address on the internet to a port of this computer."""

    def __init__(self):
        self._listener = None

    async def start(self, port: int, token: str) -> str:
        try:
            import ngrok
        except ImportError:
            raise PublicError("This copy of AI-NO has no ngrok library") from None
        try:
            opening = ngrok.forward(f"127.0.0.1:{port}", authtoken=token)
            self._listener = await asyncio.wait_for(opening, _WAIT)
        except Exception as e:
            raise PublicError(_why(str(e))) from None
        return self._listener.url()

    async def stop(self) -> None:
        listener, self._listener = self._listener, None
        if listener:
            await asyncio.wait_for(listener.close(), _WAIT)


# ── What the internet reaches ─────────────────────────────────────────


class Allowance:
    """So many requests in a minute, and a few more at once."""

    def __init__(self, a_minute: int, at_once: int):
        self._rate, self._most = a_minute / 60, at_once
        self._left, self._at = float(at_once), time.monotonic()

    def take(self) -> bool:
        now = time.monotonic()
        self._left = min(self._most, self._left + (now - self._at) * self._rate)
        self._at = now
        if self._left < 1:
            return False
        self._left -= 1
        return True


class _Gate:
    """Before anything of AI-NO: which requests get through, and how many."""

    def __init__(self, app, access: "PublicAccess"):
        self.app, self.access = app, access
        self.all = Allowance(120, 40)
        self.each: dict[str, Allowance] = {}
        self.now: Counter = Counter()

    async def __call__(self, scope, receive, send):
        from starlette.exceptions import HTTPException
        from starlette.responses import JSONResponse

        async def refuse(status: int, detail: str, **headers) -> None:
            await JSONResponse({"detail": detail}, status, headers)(scope, receive, send)

        if scope["type"] != "http":
            return
        address = _ADDRESS.fullmatch(scope["path"])
        if not address:
            return await refuse(404, "Not found")
        if scope["method"] != "POST":
            return await refuse(405, "Send a POST request", Allow="POST")
        too_many = "Too many requests. Try again in a moment"
        if not self.all.take():
            return await refuse(429, too_many, **{"Retry-After": "5"})
        flow_id = await self.access.flow_called(address[1])
        if flow_id is None:  # the same as a wrong key, so nobody finds out the names of the others
            return await refuse(401, WRONG_KEY, **{"WWW-Authenticate": "Bearer"})
        if not self.each.setdefault(flow_id, Allowance(60, 20)).take():
            return await refuse(429, too_many, **{"Retry-After": "5"})
        if self.now[flow_id] >= AT_ONCE:
            return await refuse(503, too_many, **{"Retry-After": "1"})

        got = 0

        async def receive_some():
            nonlocal got
            message = await receive()
            got += len(message.get("body", b""))
            if got > MOST_BYTES:
                raise HTTPException(413, f"Send at most {MOST_BYTES // 1024**2} MB at once")
            return message

        self.now[flow_id] += 1
        try:
            await self.app(scope, receive_some, send)
        finally:
            self.now[flow_id] -= 1


def _application(access: "PublicAccess", db_client):
    from fastapi import FastAPI

    from app.api.v1.endpoints.endpoint import predict_router

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.state.db_client = db_client
    app.include_router(predict_router, prefix="/api/v1")
    return _Gate(app, access)


class _Listener:
    """The small application on a free port of this computer."""

    async def start(self, app) -> int:
        import uvicorn

        class Server(uvicorn.Server):
            def capture_signals(self):  # Ctrl+C is for the server of AI-NO
                return contextlib.nullcontext()

        place = socket.socket()
        place.bind(("127.0.0.1", 0))
        config = uvicorn.Config(
            app,
            log_config=None,
            access_log=False,
            lifespan="off",
            server_header=False,
            limit_concurrency=100,
            timeout_graceful_shutdown=3,
        )
        self._server = Server(config)
        self._serving = asyncio.create_task(self._server.serve(sockets=[place]))
        while not self._server.started:
            if self._serving.done():
                raise PublicError("AI-NO could not open a port for the public address")
            await asyncio.sleep(0.01)
        return place.getsockname()[1]

    async def stop(self) -> None:
        self._server.should_exit = True
        await self._serving


# ── Which flows are public ────────────────────────────────────────────


class PublicAccess:
    """Kept in memory only, so nothing is public after AI-NO opens again."""

    def __init__(self, tunnel=None):
        self._tunnel = tunnel or NgrokTunnel()
        self._db_client = None
        self._until: dict[str, float] = {}  # flow -> when it ends
        self._listener: _Listener | None = None
        self._watching: asyncio.Task | None = None
        self._lock = asyncio.Lock()
        self.address: str | None = None

    def start(self, db_client) -> None:
        self._db_client = db_client

    async def stop(self) -> None:
        """Nothing is public any more."""
        self._until.clear()
        async with self._lock:
            await self._close()

    def flows(self) -> dict[str, float]:
        now = time.time()
        return {flow_id: until for flow_id, until in list(self._until.items()) if until > now}

    async def flow_called(self, name: str) -> str | None:
        """The public flow with this name in its address."""
        from app.db.sql.repositories.endpoint import EndpointRepository

        flow_id = await EndpointRepository(self._db_client).flow_of(name)
        return flow_id if flow_id in self.flows() else None

    @staticmethod
    def has_token() -> bool:
        return credentials.read(_TOKEN) is not None

    @staticmethod
    def forget_token() -> None:
        credentials.delete(_TOKEN)

    async def turn_on(self, flow_id: str, token: str | None = None) -> None:
        """For some hours from now. A new token is kept once ngrok has taken it."""
        if offline.is_on():
            raise PublicError(str(offline.WorkingOfflineError()))
        async with self._lock:
            if token:
                await self._close()
            if self.address is None:
                known = token or await asyncio.to_thread(credentials.read, _TOKEN)
                if not known:
                    raise PublicError("Enter the token of your ngrok account")
                await self._open(known)
                if token:
                    await asyncio.to_thread(credentials.write, _TOKEN, token)
            self._until[flow_id] = time.time() + HOURS * 3600

    async def turn_off(self, flow_id: str) -> None:
        self.forget(flow_id)
        async with self._lock:
            if not self.flows():
                await self._close()

    def forget(self, flow_id: str) -> None:
        """At once, and from any thread. The tunnel closes a little later if it was the last."""
        self._until.pop(flow_id, None)

    # ── With the lock held ──

    async def _open(self, token: str) -> None:
        self._listener = _Listener()
        try:
            port = await self._listener.start(_application(self, self._db_client))
            self.address = await self._tunnel.start(port, token)
        except BaseException:
            await self._close()
            raise
        self._watching = asyncio.create_task(self._watch())

    async def _close(self) -> None:
        self.address = None
        watching, self._watching = self._watching, None
        if watching and watching is not asyncio.current_task():
            watching.cancel()
        try:
            await self._tunnel.stop()
        except Exception as e:  # its port closes now, so it leads nowhere
            logger.warning("The tunnel did not close properly: %s", type(e).__name__)
        listener, self._listener = self._listener, None
        if listener:
            await listener.stop()

    async def _watch(self) -> None:
        """Close the tunnel after the last flow, whose time was over or which was deleted."""
        while True:
            await asyncio.sleep(_LOOKS)
            async with self._lock:
                if not self.flows():
                    await self._close()
                    return


public = PublicAccess()
