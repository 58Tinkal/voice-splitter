"""Shared pytest fixtures for backend API integration tests."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend import rate_limit
from backend.config import Settings

# Importing backend.main creates the module-level app from env/.env.backend.
# That local file may require an LLM key that tests do not have, so isolate
# the import from the developer's local environment and restore it afterwards.
_previous_extractor_mode = os.environ.get("VOICE_EXTRACTOR_MODE")
os.environ["VOICE_EXTRACTOR_MODE"] = "mock"
try:
    from backend.main import create_app
finally:
    if _previous_extractor_mode is None:
        os.environ.pop("VOICE_EXTRACTOR_MODE", None)
    else:
        os.environ["VOICE_EXTRACTOR_MODE"] = _previous_extractor_mode

TRIP_MEMBERS = [
    {"name": "Rahul", "upi_id": "rahul@upi"},
    {"name": "Priya", "upi_id": "priya@upi"},
    {"name": "Aman", "upi_id": "aman@upi"},
]

HINGLISH_BILL_TRANSCRIPT = (
    "Rahul ne 1200 rupees diye. Paneer tikka 400, biryani 500, beer 300. "
    "Aman ko beer se exclude karo. Rahul, Priya, Aman share karenge."
)

TEST_EMAIL = "tester@example.com"
TEST_PASSWORD = "correct-horse-battery-staple-42"


@pytest.fixture
def app(tmp_path: Path):
    rate_limit.reset()
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'voice_splitter_test.db'}",
        extractor_mode="mock",
    )
    return create_app(settings)


@pytest.fixture
def anon_client(app) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def client(anon_client: TestClient) -> TestClient:
    response = anon_client.post(
        "/api/auth/signup", json={"email": TEST_EMAIL, "password": TEST_PASSWORD}
    )
    assert response.status_code == 201, response.text
    return anon_client


def create_trip_group(client: TestClient, *, name: str = "Goa Trip") -> dict:
    response = client.post("/api/groups", json={"name": name, "members": TRIP_MEMBERS})
    assert response.status_code == 201, response.text
    return response.json()


def post_transcript(
    client: TestClient, group_id: str, transcript: str, idempotency_key: str
):
    return client.post(
        "/api/voice-expense",
        json={"group_id": group_id, "transcript": transcript},
        headers={"Idempotency-Key": idempotency_key},
    )
