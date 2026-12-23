"""Shared pytest fixtures for backend API integration tests."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.config import Settings
from backend.main import create_app

TRIP_MEMBERS = [
    {"name": "Rahul", "upi_id": "rahul@upi"},
    {"name": "Priya", "upi_id": "priya@upi"},
    {"name": "Aman", "upi_id": "aman@upi"},
]

HINGLISH_BILL_TRANSCRIPT = (
    "Rahul ne 1200 rupees diye. Paneer tikka 400, biryani 500, beer 300. "
    "Aman ko beer se exclude karo. Rahul, Priya, Aman share karenge."
)


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'voice_splitter_test.db'}",
        extractor_mode="mock",
    )
    app = create_app(settings)
    with TestClient(app) as test_client:
        yield test_client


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
