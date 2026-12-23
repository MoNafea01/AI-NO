"""The window of an installed AI-NO, in a process of its own next to the server.

Closing the window closes AI-NO, and the other way round. Where it can't be shown, as on a
Windows without WebView2, the browser is used instead.
"""

import json
import logging
import multiprocessing
import os
import signal
import sys
import threading
import time
import urllib.request
import webbrowser

from app.core.config import settings
from app.services.window_art import CLOSING_SCRIPT, PASS_SECONDS, STARTING

logger = logging.getLogger(__name__)

_SECONDS_TO_SAVE = 5


def _wait_until_ready(url: str) -> None:
    while True:  # if the server can't start, this process ends too
        try:
            urllib.request.urlopen(f"{url}/api/v1/health", timeout=5).close()
            return
        except OSError:
            time.sleep(0.2)


class AppWindow:
    """The server's side of it."""

    def __init__(self):
        self._url: str | None = None
        self._process = None
        self._connection = None
        self._stopping = False

    def open(self, url: str) -> None:
        self._url = url
        context = multiprocessing.get_context("spawn")
        self._connection, theirs = context.Pipe()
        self._process = context.Process(target=_window_main, args=(url, theirs), daemon=True)
        self._process.start()
        theirs.close()
        threading.Thread(target=self._watch, args=(self._process,), daemon=True).start()

    def show(self) -> bool:
        """Bring it to the front; False if there is none, or not any more."""
        if not self._process:
            return False
        try:
            self._connection.send("show")
            # It may still be opening.
            return self._connection.poll(20) and self._connection.recv() == "shown"
        except (EOFError, OSError):
            return False

    def is_closing(self) -> bool:
        """The user has closed it, and the server is about to stop."""
        return bool(self._process) and self._process.exitcode in (None, 0)

    def close(self) -> None:
        """When the server stops."""
        self._stopping = True
        if self._process:
            self._connection.close()
            self._process.join(5)

    def _watch(self, process) -> None:
        process.join()
        if self._stopping:
            return
        if process.exitcode == 0:
            signal.raise_signal(signal.SIGINT)  # the server handles it like Ctrl+C
        else:
            logger.warning("The window could not be shown, so the browser is used")
            _wait_until_ready(self._url)
            webbrowser.open(self._url)


app_window = AppWindow()


# ── In the window's own process ──────────────────────────────────────


def _window_main(url: str, connection) -> None:
    from app.services.local_runner import log_to_file

    log_to_file(settings.local_data_dir)
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # Ctrl+C is the server's to handle

    import ctypes

    import webview
    from webview.platforms import winforms

    if not winforms.is_chromium:
        sys.exit("WebView2 is not installed")
    # Else Windows shows it as Python in the taskbar. The shortcuts have the same id.
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("AI-NO")
    webview.settings["ALLOW_DOWNLOADS"] = True
    window = webview.create_window(
        "AI-NO",
        html=STARTING,
        width=1200,
        height=800,
        min_size=(480, 400),
        maximized=True,
        text_select=True,
        background_color="#121212" if _is_dark() else "#FFFFFF",  # until the page is there
    )
    closing = _Closing(window, url)
    threading.Thread(target=_listen, args=(window, connection, closing), daemon=True).start()
    webview.start(
        _load_when_ready,
        (window, url),
        icon=os.path.join(os.path.dirname(os.path.dirname(sys.executable)), "aino.ico"),
        private_mode=False,
        storage_path=os.path.join(settings.local_data_dir, "window"),
    )


def _is_dark() -> bool:
    import winreg

    path = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
            return winreg.QueryValueEx(key, "AppsUseLightTheme")[0] == 0
    except OSError:
        return False


def _load_when_ready(window, url: str) -> None:
    window.events.loaded.wait(10)
    shown = time.monotonic()
    _wait_until_ready(url)
    # The server is often ready first: let the light run once, rather than flash by.
    time.sleep(max(0, shown + PASS_SECONDS - time.monotonic()))
    window.load_url(url)


def _listen(window, connection, closing: "_Closing") -> None:
    from ctypes import windll

    window.events.shown.wait()
    while True:
        try:
            connection.recv()
        except (EOFError, OSError):  # the server has stopped
            closing.now()
            return
        if closing.agreed:
            continue
        handle = window.native.Handle.ToInt32()
        if windll.user32.IsIconic(handle):
            windll.user32.ShowWindow(handle, 9)  # SW_RESTORE: as it was before
        windll.user32.SetForegroundWindow(handle)
        connection.send("shown")


class _Closing:
    """Asks before a run is stopped, and lets the page save the last edit."""

    def __init__(self, window, url: str):
        self._window, self._url = window, url
        self._busy = self.agreed = False
        window.events.closing += self._on_closing

    def now(self) -> None:
        if self.agreed:  # the user closed it, and the server stopped meanwhile
            return
        self.agreed = True
        # Not here: a page that hangs would never answer.
        show = threading.Thread(
            target=self._window.evaluate_js, args=(CLOSING_SCRIPT,), daemon=True
        )
        show.start()
        time.sleep(PASS_SECONDS)
        self._window.destroy()

    def _on_closing(self) -> bool:
        if not self.agreed and not self._busy:
            self._busy = True
            # Not here: the page can't answer while its window waits for this method.
            threading.Thread(target=self._close, daemon=True).start()
        return self.agreed

    def _close(self) -> None:
        try:
            if self._may_stop_runs() and self._is_saved():
                self.now()
        finally:
            self._busy = False

    def _may_stop_runs(self) -> bool:
        try:
            with urllib.request.urlopen(f"{self._url}/api/v1/installation/", timeout=5) as answer:
                running = json.load(answer)["running"]
        except OSError:
            return True
        return not running or self._ask("A workflow is running, and will stop. Close AI-NO?")

    def _is_saved(self) -> bool:
        # The page objects to being left while it has unsaved edits.
        check = "window.dispatchEvent(new Event('beforeunload', { cancelable: true }))"
        for _ in range(_SECONDS_TO_SAVE * 10):
            if self._window.evaluate_js(check) is not False:
                return True
            time.sleep(0.1)
        return self._ask("Your last changes could not be saved. Close AI-NO anyway?")

    def _ask(self, question: str) -> bool:
        from ctypes import windll

        yes_no_warning = 0x4 | 0x30
        owner = self._window.native.Handle.ToInt32()
        return windll.user32.MessageBoxW(owner, question, "AI-NO", yes_no_warning) == 6
