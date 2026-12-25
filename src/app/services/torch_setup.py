"""Installs PyTorch next to an installed AI-NO, removes it, or swaps its CPU and GPU versions.

The Windows installer is small because it leaves PyTorch out.  Each version goes to a folder
of its own in ``AINO_TORCH_DIR``, and ``active.txt`` names the one in use (``compute.add_torch``),
so an interrupted download never breaks the version that works.  pip only says which files are
needed and unpacks them: it can't go on with a download that AI-NO's closing or updating stopped.
"""

import errno
import hashlib
import http.client
import json
import logging
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import unquote, urlsplit

from app.core.config import settings
from app.engine import compute

logger = logging.getLogger(__name__)

VERSION = "2.16.0"  # the one in requirements.txt, which the tests run on
_INDEX = "https://download.pytorch.org/whl/"
_SOURCES = {"cpu": "cpu", "gpu": "cu132"}
# Room for the download and the unpacked files.
_NEEDS_GB = {"cpu": 1, "gpu": 6}
_CHUNK = 256 * 1024
_TRIES = 6  # in a row without anything arriving
_WAIT = 2  # seconds, longer after each of them
_DOWNLOADS = "downloads"
_WANTED = "wanted.txt"  # what was chosen in the installer, until it is there

_FULL = "Not enough disk space to install PyTorch. Free up space and try again"
_FAILED = "PyTorch could not be installed. Try again"
_NO_CONNECTION = "PyTorch could not be downloaded. Check the internet connection and try again"


class TorchSetupError(Exception):
    """Why it cannot be done, for the user."""


def _write(name: str, text: str) -> None:
    path = os.path.join(compute.torch_dir(), name)
    with open(f"{path}.tmp", "w", encoding="utf-8") as file:
        file.write(text)
    os.replace(f"{path}.tmp", path)


def _pip(*options: str) -> list[str]:
    pip = [sys.executable, "-m", "pip", "install", "--no-input", "--disable-pip-version-check"]
    return [*pip, "--only-binary", ":all:", "--no-cache-dir", "--progress-bar", "off", *options]


def _open(url: str, method: str = "GET", start: int = 0):
    headers = {"User-Agent": "AI-NO", "Accept-Encoding": "identity"}
    if start:
        headers["Range"] = f"bytes={start}-"
    return urllib.request.urlopen(
        urllib.request.Request(url, headers=headers, method=method), timeout=20
    )


def _size(url: str) -> int:
    with _open(url, "HEAD") as answer:
        return int(answer.headers["Content-Length"])


def _is_disk_full(e: OSError) -> bool:
    return e.errno == errno.ENOSPC or getattr(e, "winerror", None) == 112


class TorchSetup:
    def __init__(self):
        self._lock = threading.Lock()
        self._process: subprocess.Popen | None = None
        self._cancelled = self._is_paused = False
        self._busy: str | None = None
        self._percent: int | None = None
        self._error: str | None = None

    def state(self) -> dict:
        return {
            "version": compute.installed_torch(),
            "changeable": bool(compute.torch_dir()),
            "installing": self._busy,
            "percent": self._percent,
            "error": self._error,
        }

    def resume(self) -> None:
        """At the start: tidy up, and fetch what was chosen in the installer."""
        root = compute.torch_dir()
        if not root:
            return
        os.makedirs(root, exist_ok=True)
        self._remove_unused()
        try:
            with open(os.path.join(root, _WANTED), encoding="utf-8") as file:
                wanted = file.read().strip()
        except OSError:
            self._remove_downloads()
            return
        if wanted in _SOURCES and wanted != compute.installed_torch():
            try:
                self.install(wanted)
            except TorchSetupError as e:
                self._error = str(e)
        else:
            self._forget_wanted()

    def install(self, version: str) -> None:
        """Start the download; :meth:`state` follows it."""
        root = compute.torch_dir()
        if not root:
            raise TorchSetupError("This copy of AI-NO uses the PyTorch of its own Python")
        with self._lock:
            if self._busy:
                raise TorchSetupError("PyTorch is already being installed")
            if version == compute.installed_torch():
                return
            os.makedirs(root, exist_ok=True)
            folder = self._downloads(version)
            there = (
                sum(e.stat().st_size for e in os.scandir(folder)) if os.path.isdir(folder) else 0
            )
            if shutil.disk_usage(root).free + there < _NEEDS_GB[version] * 1e9:
                raise TorchSetupError(f"It needs {_NEEDS_GB[version]} GB of free disk space")
            self._busy, self._percent, self._error = version, None, None
            self._cancelled = self._is_paused = False
        _write(_WANTED, version)
        threading.Thread(target=self._install, args=(version,), daemon=True).start()

    def cancel(self) -> None:
        with self._lock:
            self._cancelled = True
            if self._process:
                self._process.kill()
        self._forget_wanted()

    def pause(self) -> None:
        """AI-NO is closing: the download goes on the next time."""
        self._cancelled = self._is_paused = True
        if self._process:
            self._process.kill()

    def remove(self) -> None:
        with self._lock:
            if self._busy:
                raise TorchSetupError("PyTorch is being installed")
            if compute.torch_dir():
                self._forget_wanted()
                self._remove_downloads()
                self._use("")

    def _install(self, version: str) -> None:
        root, name = compute.torch_dir(), f"{version}-{VERSION}"
        downloads, part = self._downloads(version), os.path.join(root, f"{version}.part")
        try:
            files = self._download(version, downloads)
            self._percent = 100
            shutil.rmtree(part, ignore_errors=True)
            self._run(_pip("--no-index", "--no-deps", "--target", part, *files))
            final = os.path.join(root, name)
            shutil.rmtree(final, ignore_errors=True)
            os.replace(part, final)
            with self._lock:
                self._forget_wanted()
                self._use(name)
            self._remove_downloads()
        except Exception as e:
            if not self._cancelled:
                logger.exception("Could not install PyTorch")
                if isinstance(e, OSError) and _is_disk_full(e):
                    e = TorchSetupError(_FULL)
                self._error = str(e) if isinstance(e, TorchSetupError) else _FAILED
                if self._error == _FULL:
                    self._forget_wanted()
                    self._remove_downloads()
            elif not self._is_paused:
                self._remove_downloads()
            shutil.rmtree(part, ignore_errors=True)
        finally:
            self._process = self._busy = self._percent = None

    @staticmethod
    def _downloads(version: str) -> str:
        return os.path.join(compute.torch_dir(), _DOWNLOADS, f"{version}-{VERSION}")

    @staticmethod
    def _remove_downloads() -> None:
        shutil.rmtree(os.path.join(compute.torch_dir(), _DOWNLOADS), ignore_errors=True)

    def _download(self, version: str, folder: str) -> list[str]:
        """The files of PyTorch and what it needs.  What an earlier try left in the folder is kept."""
        os.makedirs(folder, exist_ok=True)
        report = os.path.join(folder, "report.json")
        source = ["--index-url", _INDEX + _SOURCES[version], f"torch=={VERSION}"]
        self._run(_pip("--dry-run", "--ignore-installed", "--report", report, *source))
        with open(report, encoding="utf-8") as file:
            wheels = [item["download_info"] for item in json.load(file)["install"]]
        try:
            with ThreadPoolExecutor(8) as pool:
                sizes = list(pool.map(_size, [wheel["url"] for wheel in wheels]))
        except (OSError, http.client.HTTPException) as e:
            raise TorchSetupError(_NO_CONNECTION) from e
        paths, before = [], 0
        for wheel, size in zip(wheels, sizes, strict=True):
            name = os.path.basename(unquote(urlsplit(wheel["url"]).path))
            path = os.path.join(folder, name)
            if not os.path.exists(path):
                digest = wheel.get("archive_info", {}).get("hashes", {}).get("sha256")
                self._fetch(wheel["url"], path, size, digest, before, sum(sizes))
            paths.append(path)
            before += size
        return paths

    def _fetch(self, url: str, path: str, size: int, digest: str | None, before: int, total: int):
        """Download one file, going on where an earlier try stopped."""
        part, failures = f"{path}.part", 0
        while (done := os.path.getsize(part) if os.path.exists(part) else 0) < size:
            try:
                with _open(url, start=done) as answer:
                    if answer.status != 206:  # the server sends all of it again
                        done = 0
                    with open(part, "ab" if done else "wb") as file:
                        while chunk := answer.read1(_CHUNK):  # what has arrived
                            if self._cancelled:
                                raise TorchSetupError("Cancelled")
                            done += file.write(chunk)
                            self._percent = min(99, (before + done) * 100 // total)
                            failures = 0
                if done < size:
                    raise http.client.IncompleteRead(b"", size - done)
            except (OSError, http.client.HTTPException) as e:
                failures += 1
                if isinstance(e, OSError) and _is_disk_full(e):
                    raise
                if self._cancelled or failures == _TRIES:
                    raise TorchSetupError(_NO_CONNECTION) from e
                logger.warning("The download of PyTorch stopped, trying again: %s", e)
                time.sleep(_WAIT * failures)
        with open(part, "rb") as file:
            is_right = not digest or hashlib.file_digest(file, "sha256").hexdigest() == digest
        if done != size or not is_right:
            os.remove(part)
            raise TorchSetupError("The download is damaged. Try again")
        os.replace(part, path)

    def _run(self, command: list[str]) -> None:
        with self._lock:
            if self._cancelled:
                raise TorchSetupError("Cancelled")
            self._process = subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                encoding="utf-8",
                errors="replace",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        last = ""
        for line in self._process.stdout:
            if line.strip():
                last = line.strip()
                logger.info("pip: %s", last)
        if self._process.wait() != 0:
            logger.error("pip stopped: %s", last)
            words = ("no space left", "not enough space", "winerror 112", "errno 28")
            if any(text in last.casefold() for text in words):
                raise TorchSetupError(_FULL)
            raise TorchSetupError(_NO_CONNECTION if "--dry-run" in command else _FAILED)

    def _use(self, name: str) -> None:
        from app.services.inference.serving import serving
        from app.services.local_runner import local_runner
        from app.services.torch_process import torch_processes

        _write("active.txt", name)
        compute.gpu_of_this_computer.cache_clear()
        local_runner.renew_workers()  # they hold the version from before
        torch_processes.close()
        serving.restart()
        self._remove_unused()

    def _remove_unused(self) -> None:
        root, used = compute.torch_dir(), compute.active_torch()
        for name in os.listdir(root):
            path = os.path.join(root, name)
            if os.path.isdir(path) and name.startswith(("cpu", "gpu")) and name != used:
                # What a worker still has open goes at the next start.
                shutil.rmtree(path, ignore_errors=True)

    @staticmethod
    def _forget_wanted() -> None:
        try:
            os.remove(os.path.join(compute.torch_dir(), _WANTED))
        except OSError:
            pass


torch_setup = TorchSetup()


def may_quit() -> bool:
    """Only an installed copy: any other one is closed where it was started."""
    return settings.is_local and bool(compute.torch_dir())
