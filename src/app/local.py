"""Start AI-NO on this computer: ``python -m app.local``.

No account, database server, broker or Docker needed.  Everything is stored in
``~/.aino`` unless ``--data-dir`` says otherwise.
"""

import argparse
import json
import multiprocessing
import os
import socket
import sys
import threading
import time
import urllib.request
import webbrowser

_PORTS = range(8900, 8920)


def _is_running(url: str) -> bool:
    try:
        with urllib.request.urlopen(f"{url}/api/v1/health", timeout=2) as response:
            return json.load(response).get("service") == "AI-NO"
    except (OSError, ValueError):
        return False


def _is_taken(port: int) -> bool:
    with socket.socket() as probe:
        try:
            probe.bind(("127.0.0.1", port))
        except OSError:
            return True
    return False


def _find_port() -> tuple[int, bool]:
    """``(port, whether AI-NO is already there)``: another program may use the usual one."""
    for port in _PORTS:
        if not _is_taken(port):
            return port, False
        if _is_running(f"http://127.0.0.1:{port}"):
            return port, True
    return _PORTS[0], False


def _wait_for_end(processes: list[int]) -> None:
    """Until then Windows keeps their files locked."""
    if sys.platform != "win32":  # only the Windows installer needs it
        return
    import ctypes

    windows = ctypes.WinDLL("kernel32")
    windows.OpenProcess.restype = ctypes.c_void_p
    for pid in processes:
        handle = windows.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE: may wait for it
        if handle:  # else it has already ended
            windows.WaitForSingleObject(ctypes.c_void_p(handle), 30_000)
            windows.CloseHandle(ctypes.c_void_p(handle))


def _stop() -> None:
    """Close the installed AI-NO, so that its files can be replaced or removed."""
    for port in _PORTS:
        if not _is_taken(port) or not _is_running(f"http://127.0.0.1:{port}"):
            continue
        url = f"http://127.0.0.1:{port}/api/v1/installation/quit"
        try:
            request = urllib.request.Request(url, method="POST")
            with urllib.request.urlopen(request, timeout=5) as response:
                processes = json.load(response)["processes"]
        except OSError:
            continue  # a copy that was started by hand, which is not ours to close
        _wait_for_end(processes)


def _use_installed_folder() -> None:
    """Started from the Start menu: ``python/pythonw.exe`` in the folder of the installer."""
    folder = os.path.dirname(os.path.dirname(sys.executable))
    # Not "torch": this folder is on the import path, so that would be an empty package.
    os.environ["AINO_TORCH_DIR"] = os.path.join(folder, "pytorch")


def _open(url: str) -> None:
    from app.core.web import has_web_ui

    # Without a built web UI, the API's own pages are the next best thing.
    webbrowser.open(url if has_web_ui() else f"{url}/docs")


def _open_when_ready(url: str) -> None:
    for _ in range(120):
        if _is_running(url):
            _open(url)
            return
        time.sleep(0.5)


def main() -> None:
    parser = argparse.ArgumentParser(prog="aino", description="Run AI-NO on this computer")
    parser.add_argument("--port", type=int, help=f"default: {_PORTS[0]}, or the next free one")
    parser.add_argument("--data-dir", help="where projects are stored (default: ~/.aino)")
    parser.add_argument("--no-browser", action="store_true", help="do not open the browser")
    parser.add_argument("--installed", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--stop", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.stop:
        _stop()
        return

    if args.port:
        port, running = args.port, _is_running(f"http://127.0.0.1:{args.port}")
    else:
        port, running = _find_port()
    url = f"http://127.0.0.1:{port}"
    if running:
        print(f"AI-NO is already running at {url}")
        if not args.no_browser:
            _open(url)
        return

    if args.data_dir:
        # Read when the settings are first imported, and inherited by the worker process.
        os.environ["LOCAL_DATA_DIR"] = os.path.abspath(args.data_dir)

    if args.installed:
        _use_installed_folder()

    from app.core.config import settings
    from app.services.local_runner import log_to_file

    log_to_file(settings.local_data_dir)

    import uvicorn

    if not args.no_browser:
        threading.Thread(target=_open_when_ready, args=(url,), daemon=True).start()
    print(f"AI-NO is starting at {url} (press Ctrl+C to stop)")
    try:
        uvicorn.run(
            "app.main:app",
            host="127.0.0.1",
            port=port,
            log_level="warning",
            timeout_graceful_shutdown=3,  # an open live-update stream must not block closing
        )
    except KeyboardInterrupt:  # uvicorn closed properly, and passes it on
        pass


if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()
