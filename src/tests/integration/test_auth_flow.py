"""End-to-end auth: register → login → refresh rotation → logout."""


async def test_full_auth_lifecycle(client):
    email = "flow@test.com"

    r = await client.post("/api/v1/auth/register", json={"email": email, "password": "secret123"})
    assert r.status_code == 201

    r = await client.post("/api/v1/auth/register", json={"email": email, "password": "secret123"})
    assert r.status_code == 409  # duplicate

    r = await client.post("/api/v1/auth/login", data={"username": email, "password": "secret123"})
    assert r.status_code == 200
    first = r.json()

    r = await client.post("/api/v1/auth/refresh", json={"refresh_token": first["refresh_token"]})
    assert r.status_code == 200
    second = r.json()
    assert second["refresh_token"] != first["refresh_token"]

    # Old refresh token is now revoked.
    r = await client.post("/api/v1/auth/refresh", json={"refresh_token": first["refresh_token"]})
    assert r.status_code == 401

    r = await client.post("/api/v1/auth/logout", json={"refresh_token": second["refresh_token"]})
    assert r.status_code == 204

    r = await client.post("/api/v1/auth/refresh", json={"refresh_token": second["refresh_token"]})
    assert r.status_code == 401


async def test_protected_route_requires_token(client):
    r = await client.get("/api/v1/projects/")
    assert r.status_code == 401
