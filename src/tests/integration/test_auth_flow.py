"""End-to-end auth: register → login → refresh rotation → logout."""


def new_account(email):
    return {
        "email": email,
        "password": "secret123",
        "first_name": " Nour ",
        "recovery_question": " First pet? ",
        "recovery_answer": "Luna  Lovegood",
    }


async def test_full_auth_lifecycle(client):
    email = "flow@test.com"

    r = await client.post("/api/v1/auth/register", json=new_account(email))
    assert r.status_code == 201

    r = await client.post("/api/v1/auth/register", json=new_account(email))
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


async def _reset(client, answer, password="new-secret", email="flow@test.com"):
    body = {"email": email, "answer": answer, "password": password}
    r = await client.post("/api/v1/auth/recovery/reset", json=body)
    return r.status_code


async def _login(client, password):
    form = {"username": "flow@test.com", "password": password}
    return await client.post("/api/v1/auth/login", data=form)


async def test_a_forgotten_password_is_replaced_by_answering_the_question(client):
    await client.post("/api/v1/auth/register", json=new_account("flow@test.com"))
    session = (await _login(client, "secret123")).json()

    ask = "/api/v1/auth/recovery/question"
    r = await client.post(ask, json={"email": "flow@test.com"})
    assert r.json() == {"question": "First pet?"}
    assert (await client.post(ask, json={"email": "nobody@test.com"})).status_code == 404

    assert await _reset(client, "Rex") == 401
    assert await _reset(client, "luna lovegood", password="short") == 422
    assert await _reset(client, "luna lovegood", email="nobody@test.com") == 401
    assert (await _login(client, "secret123")).status_code == 200

    assert await _reset(client, " LUNA lovegood ") == 204
    assert (await _login(client, "secret123")).status_code == 401
    assert (await _login(client, "new-secret")).status_code == 200
    r = await client.post("/api/v1/auth/refresh", json={"refresh_token": session["refresh_token"]})
    assert r.status_code == 401  # whoever knew the old password is out


async def test_guessing_the_answer_is_stopped(client, db_client):
    from datetime import datetime, timedelta, timezone

    from sqlalchemy import update

    from server.models import Account

    await client.post("/api/v1/auth/register", json=new_account("flow@test.com"))
    assert [await _reset(client, f"guess {i}") for i in range(5)] == [401] * 5
    assert await _reset(client, "luna lovegood") == 403  # the right one too
    assert (await _login(client, "secret123")).status_code == 200  # the owner can still sign in

    async with db_client() as session:
        past = datetime.now(timezone.utc) - timedelta(minutes=1)
        await session.execute(update(Account).values(recovery_blocked_until=past))
        await session.commit()
    assert await _reset(client, "luna lovegood") == 204


async def test_a_name_is_required_and_only_ones_own(client, user_a, user_b):
    body = {"email": "x@test.com", "password": "secret123"}
    body |= {"recovery_question": "First pet?", "recovery_answer": "Luna"}
    for bad in ({}, {"first_name": "  "}, {"first_name": "x" * 51}):
        r = await client.post("/api/v1/auth/register", json=body | bad)
        assert r.status_code == 422, bad

    a, b = user_a["headers"], user_b["headers"]
    r = await client.put(
        "/api/v1/auth/me", json={"first_name": " Nora ", "last_name": " "}, headers=a
    )
    assert r.json() == {"email": user_a["email"], "first_name": "Nora", "last_name": None}
    assert (await client.get("/api/v1/auth/me", headers=a)).json()["first_name"] == "Nora"
    assert (await client.get("/api/v1/auth/me", headers=b)).json()["first_name"] == "Bob"
