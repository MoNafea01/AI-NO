"""Installs PyTorch next to an installed AI-NO, removes it, or swaps its CPU and GPU versions.

The Windows installer is small because it leaves PyTorch out.  Each version goes to a folder
of its own in ``AINO_TORCH_DIR``, and ``active.txt`` names the one in use (``compute.add_torch``),
so an interrupted download never breaks the version that works.
"""

import logging
import os
import shutil
import subprocess
import sys
import threading

from app.core.config import settings
from app.engine import compute

logger = logging.getLogger(__name__)

VERSION = "2.16.0"  # the one in requirements.txt, which the tests run on
_INDEX = "https://download.pytorch.org/whl/"
_SOURCES = {"cpu": "cpu", "gpu": "cu132"}
# Room for the download and the unpacked files.
_NEEDS_GB = {"cpu": 1, "gpu": 6}
_SMALL = 20_000_000  # bytes; the libraries PyTorch needs say nothing about the progress
_WANTED = "wanted.txt"  # what was chosen in the installer, until it is there


class TorchSetupError(Exception):
    """Why it cannot be done, for the user."""


def _write(name: str, text: str) -> None:
    path = os.path.join(compute.torch_dir(), name)
    with open(f"{path}.tmp", "w", encoding="utf-8") as file:
        file.write(text)
    os.replace(f"{path}.tmp", path)


def _command(version: str, folder: str) -> list[str]:
    pip = [sys.executable, "-m", "pip", "install", "--no-input", "--disable-pip-version-check"]
    options = ["--only-binary", ":all:", "--no-cache-dir", "--progress-bar", "raw"]
    source = ["--index-url", _INDEX + _SOURCES[version]]
    return [*pip, *options, "--target", folder, *source, f"torch=={VERSION}"]


class TorchSetup:
    def __init__(self):
        self._lock = threading.Lock()
        self._process: subprocess.Popen | None = None
        self._cancelled = False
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
            if shutil.disk_usage(root).free < _NEEDS_GB[version] * 1e9:
                raise TorchSetupError(f"It needs {_NEEDS_GB[version]} GB of free disk space")
            self._busy, self._percent, self._error = version, None, None
            self._cancelled = False
        _write(_WANTED, version)
        threading.Thread(target=self._install, args=(version,), daemon=True).start()

    def cancel(self) -> None:
        with self._lock:
            self._cancelled = True
            if self._process:
                self._process.kill()
        self._forget_wanted()

    def pause(self) -> None:
        """AI-NO is closing: the download starts over the next time."""
        self._cancelled = True
        if self._process:
            self._process.kill()

    def remove(self) -> None:
        with self._lock:
            if self._busy:
                raise TorchSetupError("PyTorch is being installed")
            if compute.torch_dir():
                self._forget_wanted()
                self._use("")

    def _install(self, version: str) -> None:
        part = os.path.join(compute.torch_dir(), f"{version}.part")
        name = f"{version}-{VERSION}"
        try:
            shutil.rmtree(part, ignore_errors=True)
            self._download(version, part)
            final = os.path.join(compute.torch_dir(), name)
            shutil.rmtree(final, ignore_errors=True)
            os.replace(part, final)
            with self._lock:
                self._forget_wanted()
                self._use(name)
        except Exception as e:
            if not self._cancelled:
                logger.exception("Could not install PyTorch")
                known = isinstance(e, TorchSetupError)
                self._error = str(e) if known else "PyTorch could not be installed. Try again"
                if known and "disk space" in str(e).casefold():
                    self._forget_wanted()
            shutil.rmtree(part, ignore_errors=True)
        finally:
            self._process = self._busy = self._percent = None

    def _download(self, version: str, folder: str) -> None:
        with self._lock:
            if self._cancelled:
                raise TorchSetupError("Cancelled")
            self._process = subprocess.Popen(
                _command(version, folder),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                encoding="utf-8",
                errors="replace",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        last = ""
        for line in self._process.stdout:
            words = line.split()
            if len(words) == 4 and words[0] == "Progress" and words[3].isdigit():
                done, total = int(words[1]), int(words[3])
                if total > _SMALL:
                    self._percent = min(99, done * 100 // total)
            elif words:
                last = line.strip()
                logger.info("pip: %s", last)
        if self._process.wait() != 0:
            logger.error("pip stopped: %s", last)
            lowered = last.casefold()
            if any(
                text in lowered
                for text in ("no space left", "not enough space", "winerror 112", "errno 28")
            ):
                raise TorchSetupError(
                    "Not enough disk space to install PyTorch. Free up space and try again"
                )
            raise TorchSetupError(
                "PyTorch could not be downloaded. Check the internet connection and try again"
            )
        self._percent = 100

    def _use(self, name: str) -> None:
        from app.services.local_runner import local_runner

        _write("active.txt", name)
        compute.gpu_of_this_computer.cache_clear()
        local_runner.renew_workers()  # they hold the version from before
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
