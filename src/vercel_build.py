"""What Vercel does once for each version: build the web UI, and update the database."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parent


def build_web_ui() -> None:
    npm = shutil.which("npm") or sys.exit("npm is needed to build the web UI")
    for command in (["ci"], ["run", "build"]):
        subprocess.run([npm, *command], cwd=SRC / "web", check=True)


def update_database() -> None:
    if os.environ.get("VERCEL_ENV") != "production":  # a trial must not change the real one
        return
    # Changing tables goes past the connection pool where there is one.
    address = os.environ.get("DATABASE_URL_UNPOOLED") or os.environ.get("DATABASE_URL")
    if not address:
        sys.exit("DATABASE_URL is missing: connect a PostgreSQL database to this project")
    env = {**os.environ, "DATABASE_URL": address}
    subprocess.run([sys.executable, "-m", "server.migrate"], cwd=SRC, env=env, check=True)


if __name__ == "__main__":
    build_web_ui()
    update_database()
