"""The account on the server that this copy of AI-NO is signed in to, if any.

Without one the user is a guest, and nothing contacts the server. The password only passes through:
what is kept is the refresh token, in the system's credential store. The server replaces that token
each time it is used.
"""

import http.client
import ipaddress
import json
import logging
import os
import re
import shutil
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

from dotenv import dotenv_values

from app.core.config import settings
from app.services import offline
from app.services.credentials import credentials

logger = logging.getLogger(__name__)

_CHECK_EVERY = 1800  # seconds; each time wakes up the server
_CHECK_OFFLINE = 30
_LONG = 300  # seconds without an answer, for files
_PIECE = 1024 * 1024


class AccountError(Exception):
    """Why it cannot be done, for the user, with the HTTP status that says the same."""

    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.status = status


class _ByChoiceError(AccountError):
    def __init__(self):
        super().__init__(str(offline.WorkingOfflineError()), 503)


class _OfflineError(AccountError):
    def __init__(self):
        super().__init__("The AI-NO server can't be reached. Try again later", 503)


def _server_url() -> str:
    """``SERVER_URL`` in ``server.env`` of the data folder comes first: an update leaves it alone."""
    path = os.path.join(settings.local_data_dir, "server.env")
    # Notepad may put a byte order mark at the start.
    own = dotenv_values(path, encoding="utf-8-sig").get("SERVER_URL")
    return (own or settings.SERVER_URL).strip().rstrip("/")


def _is_safe(url: str) -> bool:
    """Passwords go over the network only encrypted."""
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "http":
        return parts.scheme == "https" and bool(parts.hostname)
    try:
        return ipaddress.ip_address(parts.hostname or "").is_loopback
    except ValueError:
        return parts.hostname == "localhost"


def _reason(answer: bytes) -> str | None:
    """What the server says is wrong."""
    try:
        detail = json.loads(answer)["detail"]
        return detail if isinstance(detail, str) else str(detail[0]["msg"])
    except (ValueError, KeyError, IndexError, TypeError):
        return None


def _says_why(answer: bytes) -> bool:
    """Whether AI-NO itself refused, and not something in front of it."""
    try:
        return "detail" in json.loads(answer)
    except (ValueError, TypeError):
        return False


class AccountLink:
    def __init__(self):
        self._lock = threading.RLock()  # a refresh token works once
        self._url: str | None = None
        self._session: dict | None = None  # email, refresh_token, first_name, last_name
        self._access: str | None = None  # a token that works for some minutes
        self._online: bool | None = None
        self._version: str | None = None  # of the server, when it answered last
        self._verified = False  # since AI-NO started
        self._checked_at = float("-inf")
        self._notice: str | None = None

    def state(self) -> dict:
        """Asks the server too, now and then, when somebody is signed in."""
        with self._lock:
            self._load()
            by_choice = offline.is_on()
            every = _CHECK_EVERY if self._online else min(_CHECK_EVERY, _CHECK_OFFLINE)
            if self._session and not by_choice and time.monotonic() - self._checked_at > every:
                self._check()
            session = self._session or {}
            return {
                "server": self._url,
                "server_version": self._version if session else None,
                "email": session.get("email"),
                "first_name": session.get("first_name"),
                "last_name": session.get("last_name"),
                "online": self._online if self._session and not by_choice else None,
                "offline": by_choice,
                "notice": self._notice,
            }

    def back_online(self) -> None:
        """The user works online again, so the next :meth:`state` asks the server."""
        with self._lock:
            self._online, self._checked_at = None, float("-inf")

    def sign_in(self, email: str, password: str) -> None:
        with self._lock:
            self._load()
            form = urllib.parse.urlencode({"username": email, "password": password}).encode()
            tokens = self._send("/auth/login", form, "application/x-www-form-urlencoded")
            self._keep(email, tokens)

    def sign_up(
        self,
        email: str,
        password: str,
        question: str,
        answer: str,
        first_name: str,
        last_name: str | None = None,
    ) -> None:
        with self._lock:
            self._load()
            body = {"email": email, "password": password}
            body |= {"first_name": first_name, "last_name": last_name}
            body |= {"recovery_question": question, "recovery_answer": answer}
            self._send("/auth/register", body)
            self.sign_in(email, password)

    def set_name(self, first_name: str, last_name: str | None = None) -> None:
        with self._lock:
            body = {"first_name": first_name, "last_name": last_name}
            answer = self._put("/auth/me", body)
            self._session |= {key: answer[key] for key in body}
            self._save()

    def change_password(self, current: str, password: str) -> None:
        with self._lock:
            body = {"current_password": current, "password": password}
            tokens = self._put("/auth/password", body)
            self._keep(self._session["email"], tokens)

    def change_recovery(self, current: str, question: str, answer: str) -> None:
        body = {"current_password": current}
        body |= {"recovery_question": question, "recovery_answer": answer}
        self._put("/auth/recovery", body)

    def recovery_question(self, email: str) -> str:
        with self._lock:
            self._load()
            return self._send("/auth/recovery/question", {"email": email})["question"]

    def reset_password(self, email: str, answer: str, password: str) -> None:
        with self._lock:
            self._load()
            body = {"email": email, "answer": answer, "password": password}
            self._send("/auth/recovery/reset", body)
            self.sign_in(email, password)

    def sign_out(self) -> None:
        """Works offline too; the server then forgets the session when it expires."""
        with self._lock:
            self._load()
            session = self._session
            self._forget()
            if session:
                try:
                    self._send("/auth/logout", {"refresh_token": session["refresh_token"]})
                except AccountError as e:
                    logger.info("Signed out on this computer only: %s", e)

    def who(self) -> tuple[str, str] | None:
        """``(email, server)`` that is signed in; does not ask the server."""
        with self._lock:
            self._load()
            return (self._session["email"], self._url) if self._session else None

    def request(self, who: tuple[str, str], method: str, path: str, body: dict | None = None):
        """``(status, answer)`` from the server, for that account.

        Raises ``AccountError`` if it can't be asked, or somebody else is signed in by now.
        """
        data = None if body is None else json.dumps(body).encode()
        status, answer = self._as(who, lambda auth: self._open(method, path, data, auth))
        if status == 413:  # answered by what is in front of the server
            return status, {"detail": "This project is too large for the server"}
        return status, self._parsed(answer)

    def pass_on(self, who: tuple[str, str], method: str, path: str, body, content_type: str | None):
        """``(status, headers, answer)`` to what the open file ``body`` has, all of it as it is."""
        size = body.seek(0, os.SEEK_END)
        given = {}

        def send(auth: dict):
            body.seek(0)
            if size:
                auth |= {"Content-Length": str(size)}
                auth |= {"Content-Type": content_type or "application/octet-stream"}
            given.clear()
            return self._open(
                method, path, body if size else None, auth, timeout=_LONG, given=given
            )

        status, answer = self._as(who, send)
        if status >= 400 and not _says_why(answer):
            text = (
                "This is too large for the server" if status == 413 else "The server refused this"
            )
            answer = json.dumps({"detail": text}).encode()
            given["content-type"] = "application/json"
        return status, given, answer

    def upload(self, who: tuple[str, str], path: str, file: str):
        """Send a file as a form does, piece by piece; answers like :meth:`request`."""
        name, size = os.path.basename(file), os.path.getsize(file)
        mark = uuid.uuid4().hex
        disposition = f'form-data; name="file"; filename="{name}"'
        head = f"--{mark}\r\nContent-Disposition: {disposition}\r\n\r\n".encode()
        tail = f"\r\n--{mark}--\r\n".encode()

        def pieces():
            yield head
            with open(file, "rb") as source:
                while piece := source.read(_PIECE):
                    yield piece
            yield tail

        def send(auth: dict):
            auth["Content-Type"] = f"multipart/form-data; boundary={mark}"
            auth["Content-Length"] = str(len(head) + size + len(tail))
            return self._open("POST", path, pieces(), auth, timeout=_LONG)

        status, answer = self._as(who, send)
        try:
            return status, self._parsed(answer)
        except AccountError:
            if status != 413:
                raise
            return status, {"detail": f"{name} is too large for the server"}

    def download(self, who: tuple[str, str], path: str, into) -> tuple[int, str | None]:
        """Write what the server gives to the open file ``into``.

        ``(status, Content-Disposition)``, or why not in place of the second.
        """
        named = {}

        def keep(answer) -> bytes:
            named["it"] = answer.headers.get("Content-Disposition")
            shutil.copyfileobj(answer, into)
            return b""

        status, answer = self._as(
            who, lambda auth: self._open("GET", path, None, auth, timeout=_LONG, read=keep)
        )
        return status, named.get("it") if status == 200 else _reason(answer)

    # ── Inside ──

    def _as(self, who: tuple[str, str], send) -> tuple[int, bytes]:
        """``send`` with the headers that say who asks."""
        used = None
        for _ in range(2):  # the token can have run out
            used = self._token(who, used)
            status, answer = send({"Authorization": f"Bearer {used}"})
            if status != 401:
                break
        self._online, self._checked_at = True, time.monotonic()
        return status, answer

    def _parsed(self, answer: bytes):
        try:
            return json.loads(answer) if answer else None
        except ValueError:
            raise AccountError(f"There is no AI-NO server at {self._url}") from None

    def _put(self, path: str, body: dict) -> dict | None:
        """Change something of the account that is signed in."""
        who = self.who()
        if not who:
            raise AccountError("Sign in first", 401)
        status, answer = self.request(who, "PUT", path, body)
        if status in (200, 204):
            return answer
        reason = _reason(json.dumps(answer).encode())
        if status == 404 or not reason:
            raise AccountError("The server is an older version, which can't do this")
        raise AccountError(reason, status)

    def _token(self, who: tuple[str, str], refused: str | None) -> str:
        with self._lock:
            if self.who() != who:
                raise AccountError("Sign in first", 401)
            if self._access in (None, refused):
                try:
                    self._renew()
                except AccountError as e:
                    self._note(e)
                    raise
            return self._access

    def _open(
        self,
        method: str,
        path: str,
        data,
        headers: dict,
        timeout=30,
        read=lambda answer: answer.read(),
        given: dict | None = None,
    ) -> tuple[int, bytes]:
        """``given`` gets the headers of the answer, in small letters.

        With it, a 5xx that says why is an answer too.
        """
        self._require_online()
        if not _is_safe(self._url):
            raise AccountError(f"{self._url} is not a safe address: it has to start with https://")
        headers = {"Content-Type": "application/json", "User-Agent": "AI-NO", **headers}
        request = urllib.request.Request(self._address(path), data, headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=timeout) as answer:
                self._version = answer.headers.get("X-API-Version")
                if given is not None:
                    given.update((k.lower(), v) for k, v in answer.headers.items())
                return answer.status, read(answer)
        except urllib.error.HTTPError as e:
            if e.code == 429:
                raise AccountError("Too many tries. Wait a minute and try again", 429) from None
            said = e.read()
            if e.code >= 500 and (given is None or not _says_why(said)):
                raise _OfflineError() from None
            if given is not None:
                given.update((k.lower(), v) for k, v in e.headers.items())
            return e.code, said
        except (OSError, http.client.HTTPException):
            raise _OfflineError() from None

    @staticmethod
    def _require_online() -> None:
        """Every request to the server passes here."""
        if offline.is_on():
            raise _ByChoiceError()

    def _address(self, path: str) -> str:
        # Windows tries "localhost" as ::1 first, and waits 2 seconds if only 127.0.0.1 answers.
        place = re.sub(r"^(https?://)localhost(?=[:/]|$)", r"\g<1>127.0.0.1", self._url, flags=re.I)
        return f"{place}/api/v1{path}"

    @property
    def _name(self) -> str:
        return f"AI-NO {self._url}"

    def _load(self) -> None:
        if self._url is not None:
            return
        self._url = _server_url()
        try:
            self._session = json.loads(credentials.read(self._name) or "null")
        except (OSError, ValueError):
            logger.exception("Could not read the saved session")

    def _keep(self, email: str, tokens: dict) -> None:
        kept = ("refresh_token", "first_name", "last_name")
        self._session = {"email": email, **{key: tokens.get(key) for key in kept}}
        self._access = tokens["access_token"]
        self._online, self._verified, self._notice = True, True, None
        self._checked_at = time.monotonic()
        self._save()

    def _save(self) -> None:
        try:
            credentials.write(self._name, json.dumps(self._session))
        except OSError:
            logger.exception("Could not save the session")
            self._notice = "Windows could not keep the sign-in, so it ends when AI-NO closes"

    def _forget(self) -> None:
        self._session = self._access = self._online = self._notice = None
        self._verified = False
        try:
            credentials.delete(self._name)
        except OSError:
            logger.exception("Could not remove the saved session")

    def _check(self) -> None:
        self._checked_at = time.monotonic()
        try:
            if self._verified:
                self._send("/health")
                self._online = True
            else:
                self._renew()
        except AccountError as e:
            self._note(e)

    def _renew(self) -> None:
        old = self._session
        tokens = self._send("/auth/refresh", {"refresh_token": old["refresh_token"]})
        self._keep(old["email"], tokens)

    def _note(self, error: AccountError) -> None:
        """Whether that means the session has ended, or only that the server is away."""
        if error.status == 401:
            self._forget()
            self._notice = "Your session has ended. Sign in again"
        else:
            self._online = False

    def _send(self, path: str, body: dict | bytes | None = None, kind="application/json") -> dict:
        self._require_online()
        if not _is_safe(self._url):
            raise AccountError(f"{self._url} is not a safe address: it has to start with https://")
        data = json.dumps(body).encode() if isinstance(body, dict) else body
        request = urllib.request.Request(
            self._address(path), data, {"Content-Type": kind, "User-Agent": "AI-NO"}
        )
        try:
            with urllib.request.urlopen(request, timeout=10) as answer:
                self._version = answer.headers.get("X-API-Version")
                return json.loads(answer.read() or b"{}")
        except urllib.error.HTTPError as e:
            if e.code == 429:
                raise AccountError("Too many tries. Wait a minute and try again", 429) from None
            reason = _reason(e.read())
            if e.code in (401, 403, 404, 409, 422) and reason and reason != "Not Found":
                raise AccountError(reason, e.code) from None
            if e.code >= 500:
                raise _OfflineError() from None
            raise AccountError(f"There is no AI-NO server at {self._url}") from None
        except ValueError:
            raise AccountError(f"There is no AI-NO server at {self._url}") from None
        except (OSError, http.client.HTTPException):
            raise _OfflineError() from None


account_link = AccountLink()
