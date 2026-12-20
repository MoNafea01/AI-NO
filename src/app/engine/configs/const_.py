import logging
import os

from app.core.config import settings

logger = logging.getLogger(__name__)

# Absolute directory for node execution artifacts (.pkl). Driven purely by
# ``ARTIFACT_DIR`` — never by ``debug`` — so a debug deploy and a production
# deploy write to the same, volume-backed location.
SAVING_DIR = os.path.abspath(settings.ARTIFACT_DIR)

base_dir = os.path.dirname(os.path.abspath(__file__))
