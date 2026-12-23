"""Finds a newer AI-NO on GitHub, downloads its installer and starts it.

Only an installed copy does this, and nothing is downloaded or installed before the user asks.
The installer closes AI-NO, replaces its files and opens it again (``/OPEN=1``).
"""

import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import urllib.error
import urllib.request

import app
from app.core.config import settings
from app.services import offline

logger = logging.getLogger(__name__)

_CHUNK = 256 * 1024


class UpdateError(Exception):
    """Why it cannot be done, for the user."""


def _numbers(version: str) -> tuple[int, ...] | None:
    """``v0.10.2`` as ``(0, 10, 2)``, which compares the way versions do."""
    found = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", version)
    return tuple(int(n) for n in found.groups()) if found else None


def _open(url: str, timeout: int):
    return urllib.request.urlopen(
        urllib.request.Request(url, headers={"User-Agent": "AI-NO"}), timeout=timeout
    )


def _newer_release() -> dict | None:
    """The latest published release, if it is newer than this copy and has an installer."""
    with _open(settings.RELEASES_URL, 15) as answer:
        release = json.load(answer)
    version = _numbers(release["tag_name"])
    if not version or version <= _numbers(app.__version__):
        return None
    for asset in release["assets"]:
        kind, _, digest = (asset.get("digest") or "").partition(":")
        if asset["name"].endswith(".exe") and kind == "sha256":
            return {
                "version": ".".join(map(str, version)),
                "notes": release.get("body") or "",
                "url": asset["browser_download_url"],
                "size": asset["size"],
                "sha256": digest,
            }
    return None  # its installer is still being uploaded


class Updates:
    def __init__(self):
        self._lock = threading.Lock()
        self._started = self._checking = False
        self._found: dict | None = None
        self._percent: int | None = None
        self._ready: str | None = None
        self._cancelled = False
        self._error: str | None = None

    @property
    def _folder(self) -> str:
        return os.path.join(settings.local_data_dir, "updates")

    def state(self) -> dict:
        found = self._found or {}
        return {
            "current": app.__version__,
            "checking": self._checking,
            "latest": found.get("version"),
            "notes": found.get("notes", ""),
            "size": found.get("size"),
            "percent": self._percent,
            "ready": bool(self._ready),
            "error": self._error,
        }

    def start(self) -> None:
        """At every start: remove the installer that was used, and look for a new version."""
        shutil.rmtree(self._folder, ignore_errors=True)
        self._started = True
        self.look()

    def look(self) -> None:
        """In the background, unless this copy does not update itself or the user works offline."""
        if not self._started or not settings.RELEASES_URL or offline.is_on():
            return
        if self._checking or self._found:
            return
        self._checking = True
        threading.Thread(target=self._look, daemon=True).start()

    def _look(self) -> None:
        try:
            self.check()
        except UpdateError:  # often just offline, and the user did not ask
            pass
        finally:
            self._checking = False

    def check(self) -> None:
        self._require_online()
        try:
            found = _newer_release()
        except urllib.error.HTTPError as e:
            if e.code != 404:  # nothing has been published yet
                logger.warning("Could not look for a new version: %s", e)
                raise UpdateError("GitHub can't say which version is new. Try again later") from e
            found = None
        except (OSError, ValueError, KeyError, TypeError) as e:
            logger.warning("Could not look for a new version: %s", e)
            raise UpdateError("Could not look for a new version. Are you online?") from e
        with self._lock:
            if self._percent is None and not self._ready:
                self._found = found

    def download(self) -> None:
        """In the background; :meth:`state` follows it."""
        self._require_online()
        with self._lock:
            if not self._found:
                raise UpdateError("AI-NO is up to date")
            if self._percent is not None or self._ready:
                return
            self._percent, self._error, self._cancelled = 0, None, False
        threading.Thread(target=self._download, args=(self._found,), daemon=True).start()

    def cancel(self) -> None:
        self._cancelled = True

    def install(self) -> None:
        """Start the installer, which closes AI-NO itself."""
        if not self._ready:
            raise UpdateError("The new version is not downloaded yet")
        # Not /SUPPRESSMSGBOXES: if a file can't be replaced, the user should know.
        options = ["/SILENT", "/NORESTART", "/OPEN=1"]
        folder = os.path.dirname(os.path.dirname(sys.executable))
        try:
            subprocess.Popen([self._ready, *options, f"/DIR={folder}"], cwd=self._folder)
        except OSError as e:  # such as an antivirus that has removed it
            logger.exception("Could not start the installer")
            self._ready = None
            raise UpdateError("The installer could not be started. Try again") from e

    @staticmethod
    def _require_online() -> None:
        if offline.is_on():
            raise UpdateError(str(offline.WorkingOfflineError()))

    def _download(self, found: dict) -> None:
        path = os.path.join(self._folder, f"AI-NO-Setup-{found['version']}.exe")
        try:
            os.makedirs(self._folder, exist_ok=True)
            digest, done = hashlib.sha256(), 0
            with _open(found["url"], 60) as answer, open(path, "wb") as file:
                while chunk := answer.read(_CHUNK):
                    if self._cancelled:
                        return
                    digest.update(chunk)
                    done += file.write(chunk)
                    self._percent = min(99, done * 100 // max(1, found["size"]))
            if digest.hexdigest() != found["sha256"]:
                raise UpdateError("The download is damaged. Try again")
            if not self._cancelled:
                self._ready = path
        except UpdateError as e:
            self._error = str(e)
        except OSError:
            logger.exception("Could not download the new version")
            self._error = "The new version could not be downloaded. Try again"
        finally:
            if not self._ready:
                shutil.rmtree(self._folder, ignore_errors=True)
            self._percent = None


updates = Updates()
