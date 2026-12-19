import time
from uuid import uuid4
import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from app.db import Session
from app.main import app
from app.models.user import User
from app.settings import settings

def credentials():
    return dict(email=f"{uuid4().hex}@example.org", password="a long example password")

def test_private_workspaces():
    first, second = TestClient(app), TestClient(app)
    a, b = credentials(), credentials()
    first.get("/auth/csrf")
    assert first.post("/auth/register", headers={"X-CSRF-Token": first.cookies["csrf"]}, json={**a,"password":"short"}).status_code == 422
    for client, body in [(first,a),(second,b)]:
        client.get("/auth/csrf")
        assert client.post("/auth/register", headers={"X-CSRF-Token": client.cookies["csrf"]}, json=body).status_code == 201
        client.cookies.clear()
        client.get("/auth/csrf")
        assert client.post("/auth/login", headers={"X-CSRF-Token": client.cookies["csrf"]}, json=body).status_code == 200
        assert client.get("/auth/me").json()["email"] == body["email"]
    with Session() as db:
        assert db.scalar(select(User).where(User.email==a["email"])).password_hash.startswith("$argon2id$")
    dashboard = first.get("/me/dashboard").json()
    path = "/workspaces/" + dashboard.pop("workspace_id")
    assert dashboard == dict(recent_uploads=[], saved_content=[], study_activity=[])
    assert first.get(path).status_code == 200
    foreign = second.get(path)
    missing = second.get(f"/workspaces/{uuid4()}")
    assert foreign.status_code == missing.status_code == 404
    assert foreign.json() == missing.json()
    old_session = first.cookies["session"]
    assert first.post("/auth/logout").status_code == 403
    assert first.post("/auth/logout",headers={"X-CSRF-Token":"wrong"}).status_code == 403
    assert first.post("/auth/logout",headers={"X-CSRF-Token":first.cookies["csrf"]}).status_code == 200
    assert not list(first.cookies)
    for endpoint in [path,"/auth/me","/me/dashboard"]:
        assert first.get(endpoint).status_code == 401
    first.cookies.set("session", old_session)
    assert first.get("/auth/me").status_code == 401
    assert first.get(path).status_code == 401
    first.cookies.clear()
    assert first.post("/auth/logout").status_code == 401

def test_sliding_session_renewal():
    client = TestClient(app)
    body = credentials()
    client.get("/auth/csrf")
    assert client.post("/auth/register", headers={"X-CSRF-Token": client.cookies["csrf"]}, json=body).status_code == 201
    key = settings.jwt_secret.get_secret_value()
    claims = jwt.decode(
        client.cookies["session"], key, algorithms=["HS256"],
        audience=settings.jwt_audience, issuer=settings.jwt_issuer,
    )
    now = int(time.time())
    claims["iat"] = now - settings.access_ttl_min * 30 - 5
    claims["exp"] = now + settings.access_ttl_min * 30
    old = jwt.encode(claims, key, algorithm="HS256")
    client.cookies.clear()
    client.cookies.set("session", old)
    response = client.get("/auth/me")
    assert response.status_code == 200
    fresh = response.cookies["session"]
    assert fresh != old
    renewed = jwt.decode(
        fresh, key, algorithms=["HS256"],
        audience=settings.jwt_audience, issuer=settings.jwt_issuer,
    )
    assert renewed["jti"] == claims["jti"]
    assert renewed["iat"] > claims["iat"]
    client.cookies.clear()
    client.cookies.set("session", fresh)
    assert "set-cookie" not in client.get("/auth/me").headers

@pytest.mark.parametrize("invalid",["signature","aud","iss","exp"])
def test_invalid_session(invalid):
    client = TestClient(app)
    client.get("/auth/csrf")
    assert client.post("/auth/register",headers={"X-CSRF-Token": client.cookies["csrf"]},json=credentials()).status_code == 201
    key = settings.jwt_secret.get_secret_value()
    claims = jwt.decode(client.cookies["session"],key,algorithms=["HS256"],audience=settings.jwt_audience)
    if invalid == "signature":
        key = "unrelated-test-signing-key-of-32-bytes"
    else:
        claims[invalid] = 1 if invalid == "exp" else "unrelated"
    client.cookies.clear()
    client.cookies.set("session",jwt.encode(claims,key,algorithm="HS256"))
    assert client.get("/auth/me").status_code == 401
