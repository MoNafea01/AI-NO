"""Resource identifiers.

Ids are UUIDs, written as lowercase strings everywhere outside the database, so
rows created on different computers never clash when projects are synced.  They
are version 7 (time-ordered): sorting by id is sorting by creation.
"""

import secrets
import threading
import time
import uuid
from typing import Annotated, Any

from pydantic import BeforeValidator, WithJsonSchema

_lock = threading.Lock()
_last = 0


def new_id() -> str:
    """Return a new id, greater than every id made earlier by this process."""
    global _last
    seconds, nanoseconds = divmod(time.time_ns(), 1_000_000_000)
    milliseconds, rest = divmod(nanoseconds, 1_000_000)
    # 48 bits of milliseconds, then 12 bits of fraction.
    stamp = ((seconds * 1000 + milliseconds) << 12) | (rest * 4096 // 1_000_000)
    with _lock:
        _last = stamp = max(stamp, _last + 1)
    value = (stamp >> 12) << 80 | 0x7 << 76 | (stamp & 0xFFF) << 64
    return str(uuid.UUID(int=value | 0b10 << 62 | secrets.randbits(62)))


def parse_id(value: Any) -> str | None:
    """Return the canonical form of an id, or None if it is not one."""
    try:
        return str(uuid.UUID(value)) if isinstance(value, str) else None
    except ValueError:
        return None


def _validate(value: Any) -> str:
    parsed = parse_id(value)
    if parsed is None:
        raise ValueError("must be a UUID string")
    return parsed


# For request and response models, path and query parameters.
Id = Annotated[
    str, BeforeValidator(_validate), WithJsonSchema({"type": "string", "format": "uuid"})
]
