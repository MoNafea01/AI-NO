"""The server edition: accounts, PostgreSQL and Celery around the same ``app``.

``server`` imports ``app``, never the other way round, and it is not in what users install.
"""

import sys

from app.core import config as app_config

from .config import ServerSettings

# ``app`` runs without accounts unless it is told otherwise, and its modules take the settings
# when they are imported. So this comes before them, whatever part of the server starts first.
_early = [
    name
    for name, module in sys.modules.items()
    if name.startswith("app.") and module is not app_config and hasattr(module, "settings")
]
if _early:
    raise RuntimeError(f"Import 'server' before {', '.join(_early)}")
app_config.settings = ServerSettings()
