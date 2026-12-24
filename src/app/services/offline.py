"""Working offline, which the user can choose: nothing contacts the server or looks for updates.

What the user asks for by hand, such as an update or PyTorch, is not part of it. A file says that it is on, so
that it is known at every start before anything else is read.
"""

import os

from app.core.config import settings


class WorkingOfflineError(Exception):
    def __init__(self):
        super().__init__("You are working offline. Go online first")


def _path() -> str:
    return os.path.join(settings.local_data_dir, "offline")


def is_on() -> bool:
    return os.path.exists(_path())


def switch(on: bool) -> None:
    if on:
        with open(_path(), "w"):
            pass
    elif is_on():
        os.remove(_path())
