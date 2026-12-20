"""Shared test fixtures for AI-NO test suite."""

import os
import tempfile

import pytest

# Read once at import time by the engine, so set before anything imports ``app``.
_TMP = tempfile.mkdtemp(prefix="aino_tests_")
os.environ["ARTIFACT_DIR"] = os.path.join(_TMP, "artifacts")
os.environ["FILE_STORAGE_PATH"] = os.path.join(_TMP, "files")


@pytest.fixture(scope="session", autouse=True)
def override_settings():
    """Force test-specific settings without touching .env, and disable the
    rate limiter so repeated calls in a session don't start returning 429."""
    os.environ["SECRET_KEY"] = "test-secret-key-for-pytest"
    os.environ["ENV"] = "testing"
    os.environ["POSTGRES_MAIN_DB"] = "aino_test_db"

    from app.core.security import limiter

    limiter.enabled = False
    yield


@pytest.fixture
def auth_headers():
    """Generate a valid JWT for test authentication."""
    from app.core.auth import create_access_token

    token = create_access_token({"sub": "test@test.com", "user_id": "0192f0c1-2b3a-7c4d-8e5f-000000000001"})
    return {"Authorization": f"Bearer {token}"}
