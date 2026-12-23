"""Tests for cross-group nets, settlement UTRs, aliases, and categories."""

from __future__ import annotations

from fastapi.testclient import TestClient

from backend.categories import classify_category
from backend.schemas import ParsedExpense
from backend.tests.conftest import (
    HINGLISH_BILL_TRANSCRIPT,
    TEST_EMAIL,
    TEST_PASSWORD,
    create_trip_group,
    post_transcript,
)


def _signup(
    client: TestClient, email: str, password: str, *, name: str | None = None
) -> dict:
    payload: dict[str, str] = {"email": email, "password": password}
    if name is not None:
        payload["name"] = name
    response = client.post("/api/auth/signup", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def _create_group(client: TestClient, name: str, members: list[dict]) -> dict:
    response = client.post("/api/groups", json={"name": name, "members": members})
    assert response.status_code == 201, response.text
    return response.json()


def _member_id(group: dict, name: str) -> str:
    return next(member["id"] for member in group["members"] if member["name"] == name)


def _confirm(client: TestClient, group_id: str, parsed: ParsedExpense, key: str):
    return client.post(
        f"/api/groups/{group_id}/expenses",
        json={"transcript": "test bill", "parsed": parsed.model_dump()},
        headers={"Idempotency-Key": key},
    )


# ---------------------------------------------------------------------------
# Bundle 2: cross-group net summary
# ---------------------------------------------------------------------------


def test_cross_group_net_summary_and_pairwise_netting(app):
    with TestClient(app) as alice_client:
        alice_user = _signup(
            alice_client, "alice@example.com", "alice-password-123", name="Alice"
        )
        with TestClient(app) as bob_client:
            bob_user = _signup(
                bob_client, "bob@example.com", "bob-password-123", name="Bob"
            )

            def members() -> list[dict]:
                return [
                    {"name": "Alice", "user_id": alice_user["id"], "upi_id": None},
                    {"name": "Bob", "user_id": bob_user["id"], "upi_id": None},
                ]

            group_one = _create_group(alice_client, "Trip One", members())
            group_two = _create_group(alice_client, "Trip Two", members())

            # Group one: Alice paid 1000 for a shared dinner (+500 / -500).
            first = _confirm(
                alice_client,
                group_one["id"],
                ParsedExpense(
                    payer_name="Alice",
                    participants=["Alice", "Bob"],
                    items=[{"name": "dinner", "amount_paise": 100_000}],
                ),
                "cross-1",
            )
            assert first.status_code == 201, first.text
            # Group two: Bob paid 600 for a shared dinner (+300 / -300).
            second = _confirm(
                alice_client,
                group_two["id"],
                ParsedExpense(
                    payer_name="Bob",
                    participants=["Alice", "Bob"],
                    items=[{"name": "dinner", "amount_paise": 60_000}],
                ),
                "cross-2",
            )
            assert second.status_code == 201, second.text

            summary = alice_client.get("/api/me/balances")
            assert summary.status_code == 200, summary.text
            body = summary.json()
            assert [row["group_name"] for row in body["groups"]] == [
                "Trip Two",
                "Trip One",
            ]
            by_group = {row["group_name"]: row["net_paise"] for row in body["groups"]}
            assert by_group == {"Trip One": 50_000, "Trip Two": -30_000}
            assert body["total_owed_to_me_paise"] == 50_000
            assert body["total_i_owe_paise"] == 30_000
            assert body["net_paise"] == 20_000
            assert body["pairwise_suggestions"] == [
                {
                    "user_id": bob_user["id"],
                    "name": "Bob",
                    "net_paise": 20_000,
                }
            ]

            # The same data from Bob's side is the mirror image.
            bob_summary = bob_client.get("/api/me/balances").json()
            assert bob_summary["net_paise"] == -20_000
            assert bob_summary["pairwise_suggestions"] == [
                {
                    "user_id": alice_user["id"],
                    "name": "Alice",
                    "net_paise": -20_000,
                }
            ]

        with TestClient(app) as anonymous:
            assert anonymous.get("/api/me/balances").status_code == 401


# ---------------------------------------------------------------------------
# Bundle 3: partial settlements with UTR + note
# ---------------------------------------------------------------------------


def test_partial_settlement_with_utr_note_and_audit(client: TestClient):
    group = create_trip_group(client)
    group_id = group["id"]
    created = post_transcript(
        client, group_id, HINGLISH_BILL_TRANSCRIPT, "utr-bill"
    )
    assert created.status_code == 201, created.text

    before = client.get(f"/api/groups/{group_id}").json()
    settlement = next(row for row in before["settlements"] if row["from_name"] == "Aman")
    half = settlement["amount_paise"] // 2
    assert half > 0

    paid = client.post(
        f"/api/groups/{group_id}/payments",
        json={
            "from_member_id": settlement["from_member_id"],
            "to_member_id": settlement["to_member_id"],
            "amount_paise": half,
            "method": "upi",
            "upi_ref": "123456789012",
            "note": "GPay UTR",
        },
    )
    assert paid.status_code == 201, paid.text
    body = paid.json()
    payment = body["payments"][0]
    assert payment["amount_paise"] == half
    assert payment["upi_ref"] == "123456789012"
    assert payment["note"] == "GPay UTR"

    # The partial payment reduces the debtor's debt by exactly the amount.
    balances = {row["name"]: row["balance_paise"] for row in body["balances"]}
    assert balances["Aman"] == -30_000 + half
    assert sum(balances.values()) == 0

    # Audit keeps the reference in the immutable snapshot.
    audit = client.get(f"/api/groups/{group_id}/audit").json()
    entry = next(row for row in audit if row["action"] == "payment_recorded")
    assert entry["new_values"]["amount_paise"] == half
    assert entry["new_values"]["upi_ref"] == "123456789012"
    assert entry["new_values"]["note"] == "GPay UTR"

    # The rest of the debt can still be settled afterwards.
    rest = client.get(f"/api/groups/{group_id}").json()
    for row in rest["settlements"]:
        if row["from_member_id"] == settlement["from_member_id"]:
            remaining = client.post(
                f"/api/groups/{group_id}/payments",
                json={
                    "from_member_id": row["from_member_id"],
                    "to_member_id": row["to_member_id"],
                    "amount_paise": row["amount_paise"],
                    "method": "external",
                },
            )
            assert remaining.status_code == 201, remaining.text
    final = {row["name"]: row["balance_paise"] for row in client.get(f"/api/groups/{group_id}").json()["balances"]}
    assert final["Aman"] == 0


def test_settlement_utr_validation(client: TestClient):
    group = create_trip_group(client)
    group_id = group["id"]
    assert post_transcript(client, group_id, HINGLISH_BILL_TRANSCRIPT, "utr-bad-bill").status_code == 201
    settlement = client.get(f"/api/groups/{group_id}").json()["settlements"][0]

    base = {
        "from_member_id": settlement["from_member_id"],
        "to_member_id": settlement["to_member_id"],
        "amount_paise": 100,
        "method": "upi",
    }
    for bad_ref in ("12345", "12345678901a", "1234567890123", 123456789012, True):
        response = client.post(
            f"/api/groups/{group_id}/payments", json={**base, "upi_ref": bad_ref}
        )
        assert response.status_code == 422, (bad_ref, response.text)
    assert client.get(f"/api/groups/{group_id}").json()["payments"] == []


# ---------------------------------------------------------------------------
# Bundle 4: aliases + categories
# ---------------------------------------------------------------------------


def test_member_alias_management_and_voice_resolution(client: TestClient):
    group = create_trip_group(client)
    group_id = group["id"]
    rahul = _member_id(group, "Rahul")

    added = client.post(
        f"/api/groups/{group_id}/members/{rahul}/aliases", json={"alias": "Rahu"}
    )
    assert added.status_code == 200, added.text
    member = next(row for row in added.json()["members"] if row["id"] == rahul)
    assert member["aliases"] == ["Rahu"]

    # Adding the same alias again (with whitespace/case noise) is idempotent.
    again = client.post(
        f"/api/groups/{group_id}/members/{rahul}/aliases", json={"alias": "  rahu "}
    )
    assert again.status_code == 200
    member = next(row for row in again.json()["members"] if row["id"] == rahul)
    assert member["aliases"] == ["Rahu"]

    # An alias may not collide with another member's name.
    collision = client.post(
        f"/api/groups/{group_id}/members/{rahul}/aliases", json={"alias": "Priya"}
    )
    assert collision.status_code == 422

    # Voice extraction resolves the spoken alias to the canonical member.
    resolved = post_transcript(
        client,
        group_id,
        "Rahu ne 300 rupees diye. Dinner 300. Rahu share karega.",
        "alias-bill",
    )
    assert resolved.status_code == 201, resolved.text
    assert resolved.json()["expense"]["payer_name"] == "Rahul"

    removed = client.delete(f"/api/groups/{group_id}/members/{rahul}/aliases/Rahu")
    assert removed.status_code == 200, removed.text
    member = next(row for row in removed.json()["members"] if row["id"] == rahul)
    assert member["aliases"] == []
    missing = client.delete(f"/api/groups/{group_id}/members/{rahul}/aliases/Rahu")
    assert missing.status_code == 422


def test_member_alias_requires_group_access(app):
    with TestClient(app) as owner:
        owner.post(
            "/api/auth/signup", json={"email": TEST_EMAIL, "password": TEST_PASSWORD}
        )
        group = create_trip_group(owner)
        rahul = _member_id(group, "Rahul")

    with TestClient(app) as outsider:
        _signup(outsider, "outsider@example.com", "outsider-password-123")
        response = outsider.post(
            f"/api/groups/{group['id']}/members/{rahul}/aliases",
            json={"alias": "Hijack"},
        )
        assert response.status_code == 403

    with TestClient(app) as anonymous:
        assert (
            anonymous.post(
                f"/api/groups/{group['id']}/members/{rahul}/aliases",
                json={"alias": "Hijack"},
            ).status_code
            == 401
        )


def test_category_classification_breakdown_and_override(client: TestClient):
    group = create_trip_group(client)
    group_id = group["id"]

    created = post_transcript(client, group_id, HINGLISH_BILL_TRANSCRIPT, "category-bill")
    assert created.status_code == 201, created.text
    assert created.json()["expense"]["category"] == "Food & Dining"

    state = client.get(f"/api/groups/{group_id}").json()
    assert state["category_totals"] == [
        {"category": "Food & Dining", "total_paise": 120_000}
    ]

    override = _confirm(
        client,
        group_id,
        ParsedExpense(
            payer_name="Rahul",
            participants=["Rahul", "Priya", "Aman"],
            total_paise=10_000,
            category="Travel & Cab",
        ),
        "category-override",
    )
    assert override.status_code == 201, override.text
    assert override.json()["expense"]["category"] == "Travel & Cab"
    totals = {
        row["category"]: row["total_paise"]
        for row in client.get(f"/api/groups/{group_id}").json()["category_totals"]
    }
    assert totals == {"Food & Dining": 120_000, "Travel & Cab": 10_000}

    rejected = _confirm(
        client,
        group_id,
        ParsedExpense(
            payer_name="Rahul",
            participants=["Rahul", "Priya"],
            total_paise=1_000,
            category="Not a category",
        ),
        "category-invalid",
    )
    assert rejected.status_code == 422


def test_classify_category_is_deterministic():
    assert classify_category("Paneer tikka and beer") == "Food & Dining"
    assert classify_category("Uber cab to the airport") == "Travel & Cab"
    assert classify_category("Monthly rent and wifi bill") == "Rent & Utilities"
    assert classify_category("Kirana store vegetables") == "Groceries"
    assert classify_category("Movie tickets") == "Entertainment"
    assert classify_category("Flipkart order for shoes") == "Shopping"
    assert classify_category("Random get together") == "Other"
    assert classify_category("") == "Other"
