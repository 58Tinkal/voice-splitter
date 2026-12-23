"""Tests for the CSV ledger export."""

from __future__ import annotations

from fastapi.testclient import TestClient

from backend.ledger_export import _safe
from backend.tests.conftest import (
    HINGLISH_BILL_TRANSCRIPT,
    TEST_EMAIL,
    TEST_PASSWORD,
    create_trip_group,
    post_transcript,
)


def test_safe_escapes_formula_cells():
    assert _safe("=1+1") == "'=1+1"
    assert _safe("+SUM(A1)") == "'+SUM(A1)"
    assert _safe("-2") == "'-2"
    assert _safe("@cmd") == "'@cmd"
    assert _safe("Rahul") == "Rahul"
    assert _safe(None) == ""


def test_csv_export_contains_the_full_ledger(client: TestClient):
    group = create_trip_group(client)
    group_id = group["id"]
    created = post_transcript(
        client, group_id, HINGLISH_BILL_TRANSCRIPT, f"csv-bill-{group_id}"
    )
    assert created.status_code == 201, created.text

    state = client.get(f"/api/groups/{group_id}").json()
    settlement = state["settlements"][0]
    paid = client.post(
        f"/api/groups/{group_id}/payments",
        json={
            "from_member_id": settlement["from_member_id"],
            "to_member_id": settlement["to_member_id"],
            "amount_paise": settlement["amount_paise"],
            "method": "upi",
        },
    )
    assert paid.status_code == 201, paid.text

    response = client.get(f"/api/groups/{group_id}/export.csv")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert "attachment" in response.headers["content-disposition"]

    lines = response.text.splitlines()
    assert lines[0] == "section,date,status,label,member,amount_paise"
    assert any(line.startswith("expense,") for line in lines)
    assert any(line.startswith("share,") for line in lines)
    assert any(line.startswith("settlement,") for line in lines)
    assert any(line.startswith("audit,") for line in lines)
    assert any(",active," in line for line in lines)


def test_csv_export_requires_group_access(app):
    with TestClient(app) as owner:
        owner.post(
            "/api/auth/signup",
            json={"email": TEST_EMAIL, "password": TEST_PASSWORD},
        )
        group_id = create_trip_group(owner)["id"]

    with TestClient(app) as outsider:
        outsider.post(
            "/api/auth/signup",
            json={"email": "outsider@example.com", "password": "outsider-password-123"},
        )
        forbidden = outsider.get(f"/api/groups/{group_id}/export.csv")
        assert forbidden.status_code == 403

    with TestClient(app) as anonymous:
        assert anonymous.get(f"/api/groups/{group_id}/export.csv").status_code == 401
