from uuid import uuid4
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from app.main import app
from app.ratelimit import limit, r


def credentials():
    return dict(email=f"{uuid4().hex}@example.org", password="a long example password")


def test_limit_helper():
    key = "rl:test-unit:ident"
    r.delete(key)
    try:
        for _ in range(3):
            limit("test-unit", "ident", 3, 60)
        with pytest.raises(HTTPException) as error:
            limit("test-unit", "ident", 3, 60)
        assert error.value.status_code == 429
    finally:
        r.delete(key)


def preauth(client):
    client.get("/auth/csrf")
    return {"X-CSRF-Token": client.cookies["csrf"]}


def test_pre_login_csrf_required():
    client = TestClient(app)
    body = credentials()
    assert client.post("/auth/register", json=body).status_code == 403
    assert client.post("/auth/login", json=body).status_code == 403
    headers = preauth(client)
    assert client.post("/auth/login", headers=headers, json=body).status_code == 401
    assert client.post("/auth/register", headers=headers, json=body).status_code == 201


def test_register_ip_limit():
    client = TestClient(app)
    preauth(client)
    for _ in range(5):
        assert client.post("/auth/register", headers={"X-CSRF-Token": client.cookies["csrf"]}, json=credentials()).status_code == 201
    assert client.post("/auth/register", headers={"X-CSRF-Token": client.cookies["csrf"]}, json=credentials()).status_code == 429


def test_login_email_limit():
    client = TestClient(app)
    body = credentials()
    headers = preauth(client)
    assert client.post("/auth/register", headers=headers, json=body).status_code == 201
    client.cookies.clear()
    headers = preauth(client)
    wrong = {**body, "password": "wrong password value"}
    for _ in range(10):
        assert client.post("/auth/login", headers=headers, json=wrong).status_code == 401
    response = client.post("/auth/login", headers=headers, json=wrong)
    assert response.status_code == 429
