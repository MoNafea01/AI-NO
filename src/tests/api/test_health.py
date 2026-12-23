"""API smoke test — verifies app boots and health endpoint works."""

from fastapi.testclient import TestClient

from app import __version__


def get_client():
    from server.main import app

    return TestClient(app)


def test_health_endpoint():
    client = get_client()
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json()["version"] == __version__


def test_docs_available():
    client = get_client()
    response = client.get("/docs")
    assert response.status_code == 200


def test_openapi_available():
    client = get_client()
    response = client.get("/openapi.json")
    assert response.status_code == 200
