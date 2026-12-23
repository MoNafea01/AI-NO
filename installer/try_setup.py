"""Installs a finished ``.exe``, sees that AI-NO starts, and removes it.  For CI, not your own computer:

python installer/try_setup.py installer/dist/AI-NO-Setup-0.1.0.exe
"""

import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

PORT = 8941
QUIET = ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"]


def installation() -> dict:
    url = f"http://127.0.0.1:{PORT}/api/v1/installation/"
    for _ in range(120):
        try:
            with urllib.request.urlopen(url, timeout=5) as answer:
                return json.load(answer)
        except OSError:
            time.sleep(1)
    sys.exit("AI-NO does not start")


def main() -> None:
    setup = Path(sys.argv[1]).resolve()
    default = Path(os.environ["LOCALAPPDATA"], "Programs", "AI-NO")
    folder = Path(sys.argv[2]) if len(sys.argv) > 2 else default
    if folder.exists():
        sys.exit(f"{folder} is already there")
    subprocess.run([setup, *QUIET, "/TORCH=none", f"/DIR={folder}"], check=True, timeout=600)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as data:
        options = ["--installed", "--no-browser", "--port", str(PORT), "--data-dir", data]
        app = subprocess.Popen(
            [folder / "python" / "python.exe", "-m", "app.local", *options],
            cwd=folder,
            env={**os.environ, "RELEASES_URL": ""},
        )
        try:
            version = installation()["update"]["current"]
            if not setup.stem.endswith(version) and "Setup-" in setup.stem:
                sys.exit(f"{setup.name} holds version {version}")
            urllib.request.urlopen(
                urllib.request.Request(
                    f"http://127.0.0.1:{PORT}/api/v1/installation/quit", method="POST"
                )
            ).close()
            app.wait(60)
        finally:
            app.kill()
    subprocess.run([next(folder.glob("unins*.exe")), *QUIET], check=True, timeout=300)
    print(f"AI-NO {version} installs, starts and closes")


if __name__ == "__main__":
    main()
