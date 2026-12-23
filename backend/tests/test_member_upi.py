"""Tests for adding, editing, and clearing member UPI IDs.

UPI IDs drive the settlement payment links, so any member with group access may
maintain them and every change is audited.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from backend.tests.conftest import (
    HINGLISH_BILL_TRANSCRIPT,
    TEST_EMAIL,
    TEST_PASSWORD,
    create_trip_group,
    post_transcript,
)


def _member_id(group: dict, name: str) -> str:
    return next(member["id"] for member in group["members"] if member["name"] == name)


def _member_upi(state: dict, name: str) -> str | None:
    return next(row["upi_id"] for row in state["members"] if row["name"] == name)


def _balance_upi(state: dict, name: str) -> str | None:
    return next(row["upi_id"] for row in state["balances"] if row["name"] == name)


def _settlement_to(state: dict, name: str) -> dict:
    return next(row for row in state["settlements"] if row["to_name"] == name)


def _signup(
    client: TestClient, email: str, password: str, *, name: str | None = None
) -> dict:
    payload: dict[str, str] = {"email": email, "password": password}
    if name is not None:
        payload["name"] = name
    response = client.post("/api/auth/signup", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def _group_with_bill(client: TestClient) -> tuple[dict, str]:
    group = create_trip_group(client)
    response = post_transcript(
        client, group["id"], HINGLISH_BILL_TRANSCRIPT, f"bill-{group['id']}"
    )
    assert response.status_code == 201, response.text
    return group, group["id"]


def test_clear_add_and_edit_upi_updates_balances_and_settlement_links(
    client: TestClient,
):
    group, group_id = _group_with_bill(client)
    rahul = _member_id(group, "Rahul")

    state = client.get(f"/api/groups/{group_id}").json()
    assert _member_upi(state, "Rahul") == "rahul@upi"
    assert _balance_upi(state, "Rahul") == "rahul@upi"
    assert _settlement_to(state, "Rahul")["upi_link"] is not None

    # Clear the UPI ID: the settlement stays but has no payment link.
    cleared = client.patch(
        f"/api/groups/{group_id}/members/{rahul}", json={"upi_id": None}
    )
    assert cleared.status_code == 200, cleared.text
    state = cleared.json()
    assert _member_upi(state, "Rahul") is None
    assert _balance_upi(state, "Rahul") is None
    settlement = _settlement_to(state, "Rahul")
    assert settlement["to_upi_id"] is None
    assert settlement["upi_link"] is None
    assert (
        sum(
            row["amount_paise"]
            for row in state["settlements"]
            if row["to_name"] == "Rahul"
        )
        == 75_000
    )

    # Add a new UPI ID: the link is rebuilt from the backend, not the frontend.
    added = client.patch(
        f"/api/groups/{group_id}/members/{rahul}", json={"upi_id": "rahul.new@okhdfc"}
    )
    assert added.status_code == 200, added.text
    state = added.json()
    assert _member_upi(state, "Rahul") == "rahul.new@okhdfc"
    assert _balance_upi(state, "Rahul") == "rahul.new@okhdfc"
    assert _settlement_to(state, "Rahul")["to_upi_id"] == "rahul.new@okhdfc"
    assert "pa=rahul.new@okhdfc" in _settlement_to(state, "Rahul")["upi_link"]

    # Editing replaces the old value, and whitespace is trimmed.
    edited = client.patch(
        f"/api/groups/{group_id}/members/{rahul}",
        json={"upi_id": "  rahul.final@upi  "},
    )
    assert edited.status_code == 200, edited.text
    assert _member_upi(edited.json(), "Rahul") == "rahul.final@upi"

    # Persisted state matches the mutation responses.
    persisted = client.get(f"/api/groups/{group_id}").json()
    assert _member_upi(persisted, "Rahul") == "rahul.final@upi"

    # An unchanged UPI ID is a no-op, not a duplicate audit entry.
    audit_before = client.get(f"/api/groups/{group_id}/audit").json()
    unchanged = client.patch(
        f"/api/groups/{group_id}/members/{rahul}", json={"upi_id": "rahul.final@upi"}
    )
    assert unchanged.status_code == 200
    audit_after = client.get(f"/api/groups/{group_id}/audit").json()
    assert len(audit_after) == len(audit_before)

    # Every change is audited with old and new values.
    upi_entries = [
        entry for entry in audit_after if entry["action"] == "member_upi_updated"
    ]
    assert [entry["old_values"]["upi_id"] for entry in upi_entries] == [
        "rahul@upi",
        None,
        "rahul.new@okhdfc",
    ]
    assert [entry["new_values"]["upi_id"] for entry in upi_entries] == [
        None,
        "rahul.new@okhdfc",
        "rahul.final@upi",
    ]
    assert upi_entries[0]["new_values"]["member_name"] == "Rahul"


def test_any_group_member_can_edit_upi_but_outsiders_cannot(app):
    with TestClient(app) as owner:
        _signup(owner, TEST_EMAIL, TEST_PASSWORD, name="Owner")
        group, group_id = _group_with_bill(owner)
        priya = _member_id(group, "Priya")

        with TestClient(app) as member:
            _signup(member, "member@example.com", "member-password-123", name="Member")
            assert member.post(f"/api/groups/{group_id}/join").status_code == 200

            joined_edit = member.patch(
                f"/api/groups/{group_id}/members/{priya}",
                json={"upi_id": "priya.joined@upi"},
            )
            assert joined_edit.status_code == 200, joined_edit.text
            assert _member_upi(joined_edit.json(), "Priya") == "priya.joined@upi"

        with TestClient(app) as outsider:
            _signup(outsider, "outsider@example.com", "outsider-password-123")
            forbidden = outsider.patch(
                f"/api/groups/{group_id}/members/{priya}",
                json={"upi_id": "hijack@upi"},
            )
            assert forbidden.status_code == 403

        with TestClient(app) as anonymous:
            assert (
                anonymous.patch(
                    f"/api/groups/{group_id}/members/{priya}",
                    json={"upi_id": "anonymous@upi"},
                ).status_code
                == 401
            )


def test_upi_edit_is_validated_and_scoped_to_the_group(app):
    with TestClient(app) as owner:
        _signup(owner, TEST_EMAIL, TEST_PASSWORD)
        group_one, group_one_id = _group_with_bill(owner)
        group_two, group_two_id = _group_with_bill(owner)
        rahul_one = _member_id(group_one, "Rahul")
        rahul_two = _member_id(group_two, "Rahul")

        # A member ID from another group is a 404, never a cross-group write.
        cross_group = owner.patch(
            f"/api/groups/{group_one_id}/members/{rahul_two}",
            json={"upi_id": "cross@upi"},
        )
        assert cross_group.status_code == 404
        assert _member_upi(owner.get(f"/api/groups/{group_two_id}").json(), "Rahul") == (
            "rahul@upi"
        )

        missing = owner.patch(
            f"/api/groups/{group_one_id}/members/missing-member",
            json={"upi_id": "missing@upi"},
        )
        assert missing.status_code == 404

        for bad_body in (
            {"upi_id": "not-a-upi"},
            {"upi_id": "a@b@c"},
            {"upi_id": 123},
            {"upi_id": True},
            {"upi_id": "ok@upi", "name": "not part of the contract"},
        ):
            rejected = owner.patch(
                f"/api/groups/{group_one_id}/members/{rahul_one}", json=bad_body
            )
            assert rejected.status_code == 422, (bad_body, rejected.text)

        # Group two is untouched by all of the above.
        two = owner.get(f"/api/groups/{group_two_id}").json()
        assert _member_upi(two, "Rahul") == "rahul@upi"
