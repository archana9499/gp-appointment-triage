import secrets

import pytest
from fastapi.testclient import TestClient

from backend.auth import SESSION_COOKIE, session_hash
from backend.main import create_app


@pytest.fixture
def staff_client(tmp_path, monkeypatch):
    username = "reception-test"
    password = secrets.token_urlsafe(24)
    monkeypatch.setenv("STAFF_USERNAME", username)
    monkeypatch.setenv("STAFF_PASSWORD", password)
    monkeypatch.setenv("STAFF_SECURE_COOKIE", "true")
    app = create_app(tmp_path / "test.sqlite3")
    with TestClient(app, base_url="https://testserver") as client:
        yield client, {"username": username, "password": password}


@pytest.mark.parametrize(("method", "endpoint", "body"), [
    ("GET", "/api/requests", None),
    ("POST", "/api/requests", {"message": "Synthetic demo message"}),
    ("POST", "/api/requests/1/retry", None),
    ("POST", "/api/requests/1/clarification", {"phone": "07700 900123"}),
    ("POST", "/api/requests/1/decision", {"decision": "confirm"}),
    ("POST", "/api/requests/1/decision", {"decision": "reject"}),
])
def test_unauthenticated_requests_are_denied(staff_client, method, endpoint, body):
    client, _ = staff_client
    assert client.request(method, endpoint, json=body).status_code == 401


def test_login_hash_cookie_and_logout_revocation(staff_client):
    client, credentials = staff_client
    endpoint = "/api/session"
    assert client.post(endpoint, json=credentials | {"password": "incorrect"}).status_code == 401
    assert client.post(endpoint, json=credentials, headers={"Origin": "https://other.invalid"}).status_code == 403
    login = client.post(endpoint, json=credentials, headers={"Origin": "https://testserver"})
    assert login.json() == {"staff_id": credentials["username"]}
    cookie = login.headers["set-cookie"].lower()
    assert all(value in cookie for value in ("httponly", "secure", "samesite=strict", "path=/api"))
    token = client.cookies.get(SESSION_COOKIE)
    with client.app.state.store.connect() as db:
        staff = db.execute("SELECT password_salt, password_hash FROM staff").fetchone()
        session = db.execute("SELECT token_hash FROM staff_sessions").fetchone()
        assert len(staff["password_salt"]) == 16 and staff["password_hash"] != credentials["password"].encode()
        assert session["token_hash"] == session_hash(token)
    assert client.get(endpoint).json() == {"staff_id": credentials["username"]}
    assert client.get("/api/requests").json() == []
    assert client.delete(endpoint, headers={"Origin": "https://other.invalid"}).status_code == 403
    assert client.delete(endpoint).status_code == 200
    client.cookies.set(SESSION_COOKIE, token, path="/api")
    assert client.get("/api/requests").status_code == 401


def test_expired_session_is_rejected(staff_client):
    client, credentials = staff_client
    assert client.post("/api/session", json=credentials).status_code == 200
    with client.app.state.store.connect() as db:
        db.execute("UPDATE staff_sessions SET expires_at = 0")
    assert client.get("/api/session").status_code == 401
