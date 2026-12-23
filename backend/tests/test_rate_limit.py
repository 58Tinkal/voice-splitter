"""Unit and API tests for sliding-window rate limiting."""

from __future__ import annotations

from fastapi.testclient import TestClient

from backend import rate_limit


def test_sliding_window_allows_then_blocks_and_recovers():
    rate_limit.reset()
    limit = rate_limit.Limit(limit=2, window_seconds=10)

    assert rate_limit.retry_after("tester", limit, now=0) is None
    assert rate_limit.retry_after("tester", limit, now=1) is None
    wait = rate_limit.retry_after("tester", limit, now=2)
    assert wait is not None
    assert 8 <= wait <= 9
    # Rejected calls are not recorded, so the wait does not grow.
    assert rate_limit.retry_after("tester", limit, now=3) == 7
    # Once the window passes, the old calls expire.
    assert rate_limit.retry_after("tester", limit, now=10.1) is None


def test_limits_are_isolated_per_key():
    rate_limit.reset()
    limit = rate_limit.Limit(limit=1, window_seconds=60)

    assert rate_limit.retry_after("user:a", limit, now=0) is None
    assert rate_limit.retry_after("user:b", limit, now=0) is None
    assert rate_limit.retry_after("user:a", limit, now=0) is not None


def test_login_returns_429_with_retry_after(anon_client: TestClient):
    payload = {"email": "nobody@example.com", "password": "wrong-password"}
    statuses = [
        anon_client.post("/api/auth/login", json=payload).status_code
        for _ in range(10)
    ]
    assert statuses == [401] * 10

    blocked = anon_client.post("/api/auth/login", json=payload)
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) >= 1
    assert "Too many requests" in blocked.json()["detail"]
