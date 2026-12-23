"""Tests for completed settlement payments and re-simplified transfers."""

from __future__ import annotations

from fastapi.testclient import TestClient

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


def _member_id(group: dict, name: str) -> str:
    return next(member["id"] for member in group["members"] if member["name"] == name)


def _balances_by_name(state: dict) -> dict[str, int]:
    return {row["name"]: row["balance_paise"] for row in state["balances"]}


def _settlement_tuples(state: dict) -> list[tuple[str, str, int]]:
    return [
        (row["from_name"], row["to_name"], row["amount_paise"])
        for row in state["settlements"]
    ]


def _setup_expense(client: TestClient) -> tuple[dict, str]:
    group = create_trip_group(client)
    group_id = group["id"]
    response = post_transcript(
        client, group_id, HINGLISH_BILL_TRANSCRIPT, f"bill-{group_id}"
    )
    assert response.status_code == 201, response.text
    return group, group_id


def test_mark_payment_paid_reduces_balances_and_resimplifies(client: TestClient):
    group, group_id = _setup_expense(client)
    me = client.get("/api/auth/me").json()
    aman = _member_id(group, "Aman")
    priya = _member_id(group, "Priya")
    rahul = _member_id(group, "Rahul")

    initial = client.get(f"/api/groups/{group_id}").json()
    assert initial["payments"] == []
    assert _balances_by_name(initial) == {
        "Rahul": 75_000,
        "Priya": -45_000,
        "Aman": -30_000,
    }

    # Aman paid Rahul ₹300 via UPI: that transfer is complete.
    paid = client.post(
        f"/api/groups/{group_id}/payments",
        json={
            "from_member_id": aman,
            "to_member_id": rahul,
            "amount_paise": 30_000,
            "method": "upi",
        },
    )
    assert paid.status_code == 201, paid.text
    after_aman = paid.json()
    assert _balances_by_name(after_aman) == {
        "Rahul": 45_000,
        "Priya": -45_000,
        "Aman": 0,
    }
    assert _settlement_tuples(after_aman) == [("Priya", "Rahul", 45_000)]
    assert len(after_aman["payments"]) == 1
    payment = after_aman["payments"][0]
    assert payment["group_id"] == group_id
    assert payment["from_member_id"] == aman
    assert payment["from_name"] == "Aman"
    assert payment["to_member_id"] == rahul
    assert payment["to_name"] == "Rahul"
    assert payment["amount_paise"] == 30_000
    assert payment["amount_rupees"] == "300.00"
    assert payment["method"] == "upi"
    assert payment["created_by_user_id"] == me["id"]
    assert payment["created_by_name"] == "Tester"
    assert payment["created_at"]

    # A partial external payment re-simplifies what remains; no floating point.
    partial = client.post(
        f"/api/groups/{group_id}/payments",
        json={
            "from_member_id": priya,
            "to_member_id": rahul,
            "amount_paise": 10_000,
            "method": "external",
        },
    )
    assert partial.status_code == 201, partial.text
    after_partial = partial.json()
    assert _balances_by_name(after_partial) == {
        "Rahul": 35_000,
        "Priya": -35_000,
        "Aman": 0,
    }
    assert _settlement_tuples(after_partial) == [("Priya", "Rahul", 35_000)]
    assert {row["amount_paise"]: row["method"] for row in after_partial["payments"]} == {
        30_000: "upi",
        10_000: "external",
    }
    assert all(type(row["amount_paise"]) is int for row in after_partial["payments"])

    # Persisted state matches the mutation response.
    persisted = client.get(f"/api/groups/{group_id}").json()
    assert _balances_by_name(persisted) == _balances_by_name(after_partial)
    assert persisted["settlements"] == after_partial["settlements"]
    assert len(persisted["payments"]) == 2

    # Overpaying, wrong direction, settled debtor, self-transfer and unknown
    # member are rejected without recording anything.
    overpay = client.post(
        f"/api/groups/{group_id}/payments",
        json={
            "from_member_id": priya,
            "to_member_id": rahul,
            "amount_paise": 35_001,
            "method": "upi",
        },
    )
    assert overpay.status_code == 409
    assert "outstanding balance" in overpay.json()["detail"]

    settled_debtor = client.post(
        f"/api/groups/{group_id}/payments",
        json={
            "from_member_id": aman,
            "to_member_id": rahul,
            "amount_paise": 100,
            "method": "external",
        },
    )
    assert settled_debtor.status_code == 409

    wrong_direction = client.post(
        f"/api/groups/{group_id}/payments",
        json={
            "from_member_id": rahul,
            "to_member_id": priya,
            "amount_paise": 100,
            "method": "upi",
        },
    )
    assert wrong_direction.status_code == 409

    self_transfer = client.post(
        f"/api/groups/{group_id}/payments",
        json={
            "from_member_id": priya,
            "to_member_id": priya,
            "amount_paise": 100,
            "method": "upi",
        },
    )
    assert self_transfer.status_code == 422

    unknown_member = client.post(
        f"/api/groups/{group_id}/payments",
        json={
            "from_member_id": "missing-member",
            "to_member_id": rahul,
            "amount_paise": 100,
            "method": "upi",
        },
    )
    assert unknown_member.status_code == 422

    # Reject non-integer money, booleans, bad methods, and unknown fields.
    for bad_body in (
        {
            "from_member_id": priya,
            "to_member_id": rahul,
            "amount_paise": 100.0,
            "method": "upi",
        },
        {
            "from_member_id": priya,
            "to_member_id": rahul,
            "amount_paise": True,
            "method": "upi",
        },
        {
            "from_member_id": priya,
            "to_member_id": rahul,
            "amount_paise": 100,
            "method": "cash",
        },
        {
            "from_member_id": priya,
            "to_member_id": rahul,
            "amount_paise": 100,
            "method": "upi",
            "unexpected_field": "not part of the contract",
        },
    ):
        rejected = client.post(f"/api/groups/{group_id}/payments", json=bad_body)
        assert rejected.status_code == 422

    assert len(client.get(f"/api/groups/{group_id}").json()["payments"]) == 2


def test_payment_undo_permissions_and_audit_history(app):
    with TestClient(app) as owner:
        owner_user = _signup(
            owner, TEST_EMAIL, TEST_PASSWORD, name="Owner"
        )
        group, group_id = _setup_expense(owner)
        aman = _member_id(group, "Aman")
        rahul = _member_id(group, "Rahul")

        recorded = owner.post(
            f"/api/groups/{group_id}/payments",
            json={
                "from_member_id": aman,
                "to_member_id": rahul,
                "amount_paise": 30_000,
                "method": "upi",
            },
        )
        assert recorded.status_code == 201, recorded.text
        payment_id = recorded.json()["payments"][0]["id"]

        undone = owner.delete(f"/api/groups/{group_id}/payments/{payment_id}")
        assert undone.status_code == 200, undone.text
        restored = undone.json()
        assert restored["payments"] == []
        assert _balances_by_name(restored) == {
            "Rahul": 75_000,
            "Priya": -45_000,
            "Aman": -30_000,
        }
        assert _settlement_tuples(restored) == [
            ("Aman", "Rahul", 30_000),
            ("Priya", "Rahul", 45_000),
        ]

        missing = owner.delete(f"/api/groups/{group_id}/payments/missing-payment")
        assert missing.status_code == 404

        audit = owner.get(f"/api/groups/{group_id}/audit").json()
        assert [entry["action"] for entry in audit[-2:]] == [
            "payment_recorded",
            "payment_undone",
        ]
        assert audit[-2]["new_values"]["amount_paise"] == 30_000
        assert audit[-2]["new_values"]["method"] == "upi"
        assert audit[-2]["new_values"]["from_name"] == "Aman"
        assert audit[-2]["new_values"]["to_name"] == "Rahul"
        assert audit[-1]["old_values"]["method"] == "upi"

        with TestClient(app) as member:
            member_user = _signup(
                member, "member@example.com", "member-password-123", name="Member"
            )
            assert member.post(f"/api/groups/{group_id}/join").status_code == 200
            member_payment = member.post(
                f"/api/groups/{group_id}/payments",
                json={
                    "from_member_id": aman,
                    "to_member_id": rahul,
                    "amount_paise": 30_000,
                    "method": "external",
                },
            )
            assert member_payment.status_code == 201, member_payment.text
            member_payment_id = member_payment.json()["payments"][0]["id"]
            assert (
                member_payment.json()["payments"][0]["created_by_user_id"]
                == member_user["id"]
            )

            with TestClient(app) as another_member:
                _signup(
                    another_member,
                    "third@example.com",
                    "third-password-123",
                    name="Third",
                )
                assert (
                    another_member.post(f"/api/groups/{group_id}/join").status_code
                    == 200
                )
                forbidden_undo = another_member.delete(
                    f"/api/groups/{group_id}/payments/{member_payment_id}"
                )
                assert forbidden_undo.status_code == 403

            # The group owner can undo a payment recorded by another member.
            owner_undo = owner.delete(
                f"/api/groups/{group_id}/payments/{member_payment_id}"
            )
            assert owner_undo.status_code == 200, owner_undo.text
            assert owner_undo.json()["payments"] == []
            audit = owner.get(f"/api/groups/{group_id}/audit").json()
            assert audit[-1]["action"] == "payment_undone"
            assert audit[-1]["old_values"]["created_by_user_id"] == member_user["id"]

        with TestClient(app) as outsider:
            _signup(
                outsider,
                "outsider@example.com",
                "outsider-password-123",
                name="Outsider",
            )
            assert (
                outsider.post(
                    f"/api/groups/{group_id}/payments",
                    json={
                        "from_member_id": aman,
                        "to_member_id": rahul,
                        "amount_paise": 30_000,
                        "method": "upi",
                    },
                ).status_code
                == 403
            )
            assert (
                outsider.delete(
                    f"/api/groups/{group_id}/payments/{payment_id}"
                ).status_code
                == 403
            )

        with TestClient(app) as anonymous:
            assert (
                anonymous.post(
                    f"/api/groups/{group_id}/payments",
                    json={
                        "from_member_id": aman,
                        "to_member_id": rahul,
                        "amount_paise": 30_000,
                        "method": "upi",
                    },
                ).status_code
                == 401
            )
            assert (
                anonymous.delete(
                    f"/api/groups/{group_id}/payments/{payment_id}"
                ).status_code
                == 401
            )

        assert owner_user["id"] != member_user["id"]


def test_payments_are_scoped_per_group(client: TestClient):
    group_one = create_trip_group(client, name="Trip One")
    group_two = create_trip_group(client, name="Trip Two")
    for group in (group_one, group_two):
        response = post_transcript(
            client, group["id"], HINGLISH_BILL_TRANSCRIPT, f"bill-{group['id']}"
        )
        assert response.status_code == 201, response.text

    aman_one = _member_id(group_one, "Aman")
    rahul_one = _member_id(group_one, "Rahul")
    paid_one = client.post(
        f"/api/groups/{group_one['id']}/payments",
        json={
            "from_member_id": aman_one,
            "to_member_id": rahul_one,
            "amount_paise": 30_000,
            "method": "upi",
        },
    )
    assert paid_one.status_code == 201, paid_one.text

    # The payment in Trip One never changes Trip Two's balances or history.
    two_before = client.get(f"/api/groups/{group_two['id']}").json()
    assert two_before["payments"] == []
    assert _balances_by_name(two_before) == {
        "Rahul": 75_000,
        "Priya": -45_000,
        "Aman": -30_000,
    }
    assert len(two_before["settlements"]) == 2

    priya_two = _member_id(group_two, "Priya")
    rahul_two = _member_id(group_two, "Rahul")
    paid_two = client.post(
        f"/api/groups/{group_two['id']}/payments",
        json={
            "from_member_id": priya_two,
            "to_member_id": rahul_two,
            "amount_paise": 45_000,
            "method": "external",
        },
    )
    assert paid_two.status_code == 201, paid_two.text
    assert _balances_by_name(paid_two.json()) == {
        "Rahul": 30_000,
        "Priya": 0,
        "Aman": -30_000,
    }
    assert _settlement_tuples(paid_two.json()) == [("Aman", "Rahul", 30_000)]
    assert len(paid_two.json()["payments"]) == 1

    # Trip One is unchanged by Trip Two's payment.
    one_after = client.get(f"/api/groups/{group_one['id']}").json()
    assert _balances_by_name(one_after) == {
        "Rahul": 45_000,
        "Priya": -45_000,
        "Aman": 0,
    }
    assert _settlement_tuples(one_after) == [("Priya", "Rahul", 45_000)]
    assert len(one_after["payments"]) == 1
    assert one_after["payments"][0]["group_id"] == group_one["id"]
