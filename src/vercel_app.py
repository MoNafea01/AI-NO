"""The server on Vercel, which starts it from here. See ``pyproject.toml`` in the root folder."""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

for _name, _value in {
    "ENV": "production",
    "BUILD": os.environ.get("VERCEL_GIT_COMMIT_SHA", "")[:7],
    # There is no disk that lasts and no worker, so projects are only kept and edited.
    "ALLOW_RUNS": "false",
    "ALLOW_UPLOADS": "false",
    "FILE_STORAGE_PATH": "/tmp/aino/files",
    "ARTIFACT_DIR": "/tmp/aino/artifacts",
    # Vercel overwrites what a caller sends in it.
    "CLIENT_ADDRESS_HEADER": "x-forwarded-for",
}.items():
    os.environ.setdefault(_name, _value)

from server.main import app  # noqa: E402

__all__ = ["app"]
