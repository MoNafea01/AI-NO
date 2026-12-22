"""Engine-level persistence layer.

``EnginePersistence`` is the single entry point for all sync persistence
during workflow execution (.pkl I/O + DB writes via a sync session).
"""

from .execution import EnginePersistence

__all__ = [
    "EnginePersistence",
]
