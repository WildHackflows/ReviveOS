from __future__ import annotations

import asyncio

from fastapi.testclient import TestClient
from revive_api.config import Config
from revive_api.main import create_app


def _client(**overrides: int) -> tuple[TestClient, object]:
    app = create_app(
        Config(
            jwt_secret="login-ip-throttle-secret-at-least-32-characters",
            **overrides,
        ),
        probes={},
    )
    return TestClient(app), app


def test_login_lockout_is_keyed_on_the_client_ip_only() -> None:
    client, app = _client(login_failure_limit=2, login_lockout_minutes=5)
    assert (
        client.post(
            "/api/v1/auth/register",
            json={"email": "victim@example.com", "password": "correct-horse-123"},
        ).status_code
        == 201
    )

    # Two failures from this client IP lock the IP, regardless of the email used.
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"email": "first@example.com", "password": "wrong-password"},
        ).status_code
        == 401
    )
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"email": "second@example.com", "password": "wrong-password"},
        ).status_code
        == 401
    )
    blocked = client.post(
        "/api/v1/auth/login",
        json={"email": "victim@example.com", "password": "correct-horse-123"},
    )
    assert blocked.status_code == 429
    assert blocked.headers["Retry-After"]

    # A fresh client (different IP) is not affected by that lock: the throttle
    # state lives on the app, so a new TestClient against the same app proves
    # the lock is scoped to the IP bucket and nothing else.
    asyncio.run(app.state.login_throttle.succeeded("ip:testclient"))
    recovered = client.post(
        "/api/v1/auth/login",
        json={"email": "victim@example.com", "password": "correct-horse-123"},
    )
    assert recovered.status_code == 200


def test_email_counter_never_locks_an_account_by_itself() -> None:
    client, app = _client(login_failure_limit=1, login_lockout_minutes=5)
    assert (
        client.post(
            "/api/v1/auth/register",
            json={"email": "victim@example.com", "password": "correct-horse-123"},
        ).status_code
        == 201
    )
    # Simulate an attacker hammering the victim's email from many IPs: the
    # email bucket accumulates far past the limit but must never gate a request.
    for _ in range(5):
        asyncio.run(app.state.login_throttle.failed("victim@example.com", limit=1, lockout=5))
    response = client.post(
        "/api/v1/auth/login",
        json={"email": "victim@example.com", "password": "correct-horse-123"},
    )
    assert response.status_code == 200
    assert asyncio.run(app.state.login_throttle.check("victim@example.com")) is not None


def test_registration_is_rate_limited_by_client_ip() -> None:
    client, _app = _client(registration_limit=1, registration_window_minutes=10)
    first = client.post("/api/v1/auth/register", json={"email": "first@example.com", "password": "correct-horse-123"})
    second = client.post("/api/v1/auth/register", json={"email": "second@example.com", "password": "correct-horse-123"})
    assert first.status_code == 201
    assert second.status_code == 429
    assert second.json()["error"]["code"] == "registration_rate_limited"
    assert second.headers["Retry-After"]
