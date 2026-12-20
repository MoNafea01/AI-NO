"""Start AI-NO on this computer: ``python -m app.local``.

No account, database server, broker or Docker needed.  Everything is stored in
``~/.aino`` unless ``--data-dir`` says otherwise.
"""

import argparse
import json
import multiprocessing
import os
import threading
import time
import urllib.request
import webbrowser


def _is_running(url: str) -> bool:
    try:
        with urllib.request.urlopen(f"{url}/api/v1/health", timeout=2) as response:
            return json.load(response).get("service") == "AI-NO"
    except (OSError, ValueError):
        return False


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
    parser.add_argument("--port", type=int, default=8900)
    parser.add_argument("--data-dir", help="where projects are stored (default: ~/.aino)")
    parser.add_argument("--no-browser", action="store_true", help="do not open the browser")
    args = parser.parse_args()

    url = f"http://127.0.0.1:{args.port}"
    if _is_running(url):
        print(f"AI-NO is already running at {url}")
        if not args.no_browser:
            _open(url)
        return

    # Read when the settings are first imported, and inherited by the worker process.
    os.environ["APP_MODE"] = "local"
    if args.data_dir:
        os.environ["LOCAL_DATA_DIR"] = os.path.abspath(args.data_dir)

    import uvicorn

    if not args.no_browser:
        threading.Thread(target=_open_when_ready, args=(url,), daemon=True).start()
    print(f"AI-NO is starting at {url} (press Ctrl+C to stop)")
    uvicorn.run(
        "app.main:app",
        host="127.0.0.1",
        port=args.port,
        log_level="warning",
        timeout_graceful_shutdown=3,  # an open live-update stream must not block closing
    )


if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()
