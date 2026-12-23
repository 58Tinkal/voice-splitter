"""Authentication, session, and per-expense ownership tests."""

from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.models import AuthSession, GroupMembership, User
from backend.tests.conftest import (
    HINGLISH_BILL_TRANSCRIPT,
    TEST_EMAIL,
    TEST_PASSWORD,
    create_trip_group,
    post_transcript,
)

OTHER_EMAIL = "other@example.com"
OTHER_PASSWORD = "another-long-password-99"
CORRECTION_TRANSCRIPT = (
    "Correction: Rahul ne 1250 rupees diye. Paneer tikka 400, biryani 500, beer 350. "
    "Aman ko beer se exclude karo. Rahul, Priya, Aman share karenge."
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


def test_auth_required_and_cookie_session_lifecycle(anon_client: TestClient):
    assert anon_client.get("/api/auth/me").status_code == 401
    assert anon_client.get("/api/groups/missing").status_code == 401
    assert (
        anon_client.post(
            "/api/groups",
            json={"name": "Blocked", "members": [{"name": "A", "upi_id": None}]},
        ).status_code
        == 401
    )
    assert (
        anon_client.post(
            "/api/voice-expense",
            json={"group_id": "missing", "transcript": "Rahul paid 100."},
            headers={"Idempotency-Key": "unauth-key"},
        ).status_code
        == 401
    )

    signup = anon_client.post(
        "/api/auth/signup",
        json={"email": "  User@Example.COM ", "password": "longpassword123"},
    )
    assert signup.status_code == 201, signup.text
    body = signup.json()
    assert body["email"] == "user@example.com"
    assert body["name"] == "User"
    assert set(body) == {"id", "email", "name", "created_at"}

    cookie = signup.headers.get("set-cookie", "").lower()
    assert "voice_splitter_session=" in cookie
    assert "httponly" in cookie
    assert "samesite=lax" in cookie
    assert "path=/" in cookie

    me = anon_client.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json()["id"] == body["id"]

    duplicate = anon_client.post(
        "/api/auth/signup",
        json={"email": "USER@example.com", "password": "anotherpassword123"},
    )
    assert duplicate.status_code == 409

    logout = anon_client.post("/api/auth/logout")
    assert logout.status_code == 200
    assert anon_client.get("/api/auth/me").status_code == 401

    # Unknown email and wrong password produce the same generic error.
    unknown = anon_client.post(
        "/api/auth/login",
        json={"email": "nobody@example.com", "password": "longpassword123"},
    )
    wrong = anon_client.post(
        "/api/auth/login",
        json={"email": "user@example.com", "password": "wrong-password"},
    )
    assert unknown.status_code == 401
    assert wrong.status_code == 401
    assert unknown.json()["detail"] == wrong.json()["detail"]

    login = anon_client.post(
        "/api/auth/login",
        json={"email": "USER@example.com", "password": "longpassword123"},
    )
    assert login.status_code == 200, login.text
    assert login.json()["id"] == body["id"]
    assert anon_client.get("/api/auth/me").status_code == 200

    # Short passwords and malformed emails are rejected at the boundary.
    assert (
        anon_client.post(
            "/api/auth/signup", json={"email": "x@example.com", "password": "short"}
        ).status_code
        == 422
    )
    assert (
        anon_client.post(
            "/api/auth/signup",
            json={"email": "not-an-email", "password": "longpassword123"},
        ).status_code
        == 422
    )


def test_passwords_and_session_tokens_are_stored_hashed(client: TestClient, app):
    with app.state.session_factory() as session:
        user = session.scalar(select(User).where(User.email == TEST_EMAIL))
        assert user is not None
        assert user.password_hash.startswith("scrypt$")
        assert TEST_PASSWORD not in user.password_hash

        auth_session = session.scalar(select(AuthSession))
        assert auth_session is not None
        raw_token = client.cookies.get("voice_splitter_session")
        assert raw_token
        assert auth_session.token_hash != raw_token
        assert len(auth_session.token_hash) == 64


def test_secure_cookie_flag_behind_https_proxy(anon_client: TestClient):
    response = anon_client.post(
        "/api/auth/signup",
        json={"email": "https@example.com", "password": "longpassword123"},
        headers={"X-Forwarded-Proto": "https"},
    )
    assert response.status_code == 201, response.text
    cookie = response.headers.get("set-cookie", "").lower()
    assert "secure" in cookie


def test_only_expense_creator_can_correct_edit_or_delete(
    client: TestClient, app
):
    group = create_trip_group(client)
    group_id = group["id"]
    original_response = post_transcript(
        client, group_id, HINGLISH_BILL_TRANSCRIPT, "owner-original"
    )
    assert original_response.status_code == 201, original_response.text
    original = original_response.json()["expense"]
    assert original["created_by_user_id"]

    with TestClient(app) as other:
        other_user = _signup(other, OTHER_EMAIL, OTHER_PASSWORD)
        # Strict isolation: no access before joining through the invite link.
        assert other.get(f"/api/groups/{group_id}").status_code == 403
        assert other.get(f"/api/groups/{group_id}/audit").status_code == 403
        assert (
            post_transcript(
                other, group_id, HINGLISH_BILL_TRANSCRIPT, "blocked-before-join"
            ).status_code
            == 403
        )
        assert other.post(f"/api/groups/{group_id}/join").status_code == 200
        assert other.get(f"/api/groups/{group_id}").status_code == 200

        # Another logged-in user cannot edit, delete, or supersede my expense.
        denied_edit = other.patch(
            f"/api/groups/{group_id}/expenses/{original['id']}",
            json={
                "transcript": "Rahul ne 500 rupees diye. Rahul, Priya share karenge.",
                "expected_version": 1,
            },
        )
        assert denied_edit.status_code == 403
        denied_delete = other.delete(
            f"/api/groups/{group_id}/expenses/{original['id']}"
        )
        assert denied_delete.status_code == 403
        denied_correction = post_transcript(
            other, group_id, CORRECTION_TRANSCRIPT, "other-correction"
        )
        assert denied_correction.status_code == 403

        # The other user can add their own expense and owns that one.
        other_transcript = (
            "Priya ne 600 rupees diye. Rahul, Priya, Aman share karenge."
        )
        own_response = post_transcript(
            other, group_id, other_transcript, "other-original"
        )
        assert own_response.status_code == 201, own_response.text
        own_expense = own_response.json()["expense"]
        assert own_expense["created_by_user_id"] == other_user["id"]
        assert own_expense["created_by_user_id"] != original["created_by_user_id"]

        # I cannot edit or delete the other user's expense.
        assert (
            client.patch(
                f"/api/groups/{group_id}/expenses/{own_expense['id']}",
                json={
                    "transcript": "Priya ne 100 rupees diye. Rahul, Priya share karenge.",
                    "expected_version": 1,
                },
            ).status_code
            == 403
        )
        assert (
            client.delete(
                f"/api/groups/{group_id}/expenses/{own_expense['id']}"
            ).status_code
            == 403
        )

        # The creator can edit their own expense with deterministic recalculation.
        edited_transcript = (
            "Priya ne 700 rupees diye. Rahul, Priya, Aman share karenge."
        )
        edited = other.patch(
            f"/api/groups/{group_id}/expenses/{own_expense['id']}",
            json={"transcript": edited_transcript, "expected_version": 1},
        )
        assert edited.status_code == 200, edited.text
        edited_body = edited.json()
        edited_expense = edited_body["expense"]
        assert edited_expense["version"] == 2
        assert edited_expense["total_paise"] == 70_000
        assert edited_expense["corrects_expense_id"] == own_expense["id"]
        assert edited_expense["created_by_user_id"] == other_user["id"]
        assert edited_expense["transcript"] == edited_transcript
        assert sum(edited_expense["shares"].values()) == 70_000
        assert sum(edited_expense["balances"].values()) == 0

        # Stale edits are rejected instead of silently overwriting a newer version.
        stale = other.patch(
            f"/api/groups/{group_id}/expenses/{edited_expense['id']}",
            json={"transcript": edited_transcript, "expected_version": 1},
        )
        assert stale.status_code == 409

        # The creator can delete their own active expense; balances recalculate.
        deleted = other.delete(
            f"/api/groups/{group_id}/expenses/{edited_expense['id']}"
        )
        assert deleted.status_code == 200, deleted.text
        state = deleted.json()
        rows = {row["id"]: row for row in state["expenses"]}
        assert rows[edited_expense["id"]]["is_active"] is False
        assert rows[edited_expense["id"]]["deleted_at"] is not None
        assert rows[edited_expense["id"]]["superseded_by_id"] is None
        # Only my original expense remains active.
        active_ids = [row["id"] for row in state["expenses"] if row["is_active"]]
        assert active_ids == [original["id"]]

        audit = other.get(f"/api/groups/{group_id}/audit").json()
        assert [entry["action"] for entry in audit][-2:] == [
            "expense_edited",
            "expense_deleted",
        ]
        delete_log = audit[-1]
        assert delete_log["expense_id"] == edited_expense["id"]
        assert delete_log["old_values"]["deleted_at"] is not None

    # I can still edit and delete my own expense.
    my_edit = client.patch(
        f"/api/groups/{group_id}/expenses/{original['id']}",
        json={"transcript": CORRECTION_TRANSCRIPT, "expected_version": 1},
    )
    assert my_edit.status_code == 200, my_edit.text
    my_new = my_edit.json()["expense"]
    assert my_new["version"] == 2
    assert my_new["total_paise"] == 125_000
    assert sum(my_new["shares"].values()) == 125_000

    my_delete = client.delete(f"/api/groups/{group_id}/expenses/{my_new['id']}")
    assert my_delete.status_code == 200, my_delete.text
    final_state = my_delete.json()
    assert all(row["is_active"] is False for row in final_state["expenses"])
    assert all(row["balance_paise"] == 0 for row in final_state["balances"])
    assert final_state["settlements"] == []

    # Editing or deleting a missing/superseded expense is handled cleanly.
    assert (
        client.patch(
            f"/api/groups/{group_id}/expenses/does-not-exist",
            json={"transcript": CORRECTION_TRANSCRIPT},
        ).status_code
        == 404
    )
    assert (
        client.delete(f"/api/groups/{group_id}/expenses/does-not-exist").status_code
        == 404
    )
    assert (
        client.delete(f"/api/groups/{group_id}/expenses/{my_new['id']}").status_code
        == 409
    )


def test_list_groups_restores_owned_groups_after_relogin(anon_client: TestClient, app):
    assert anon_client.get("/api/groups").status_code == 401

    _signup(anon_client, TEST_EMAIL, TEST_PASSWORD)
    first = create_trip_group(anon_client, name="Trip One")
    second = create_trip_group(anon_client, name="Trip Two")

    listed = anon_client.get("/api/groups")
    assert listed.status_code == 200
    assert [group["name"] for group in listed.json()] == ["Trip Two", "Trip One"]

    assert anon_client.post("/api/auth/logout").status_code == 200
    assert anon_client.get("/api/groups").status_code == 401

    login = anon_client.post(
        "/api/auth/login",
        json={"email": TEST_EMAIL, "password": TEST_PASSWORD},
    )
    assert login.status_code == 200, login.text
    restored = anon_client.get("/api/groups")
    assert restored.status_code == 200
    assert {group["id"] for group in restored.json()} == {first["id"], second["id"]}

    with TestClient(app) as other:
        _signup(other, OTHER_EMAIL, OTHER_PASSWORD)
        assert other.get("/api/groups").json() == []


def test_invite_link_join_is_idempotent_and_survives_relogin(
    anon_client: TestClient, app
):
    assert anon_client.post("/api/groups/missing/join").status_code == 401

    owner = _signup(anon_client, TEST_EMAIL, TEST_PASSWORD)
    group = create_trip_group(anon_client, name="Invite Trip")
    group_id = group["id"]

    # The owner cannot accidentally create a duplicate membership row.
    own_join = anon_client.post(f"/api/groups/{group_id}/join")
    assert own_join.status_code == 200, own_join.text
    assert own_join.json()["id"] == group_id
    assert [entry["id"] for entry in anon_client.get("/api/groups").json()] == [
        group_id
    ]

    owner_expense = post_transcript(
        anon_client, group_id, HINGLISH_BILL_TRANSCRIPT, "invite-owner-bill"
    ).json()["expense"]
    assert owner_expense["created_by_user_id"] == owner["id"]

    assert anon_client.post("/api/auth/logout").status_code == 200

    with TestClient(app) as invited:
        invited_user = _signup(invited, OTHER_EMAIL, OTHER_PASSWORD)

        # Another account does not see or access the group until it joins.
        assert invited.get("/api/groups").json() == []
        assert invited.get(f"/api/groups/{group_id}").status_code == 403
        assert invited.get(f"/api/groups/{group_id}/audit").status_code == 403
        assert (
            post_transcript(
                invited, group_id, HINGLISH_BILL_TRANSCRIPT, "invite-blocked-bill"
            ).status_code
            == 403
        )
        assert invited.post("/api/groups/does-not-exist/join").status_code == 404

        joined = invited.post(f"/api/groups/{group_id}/join")
        assert joined.status_code == 200, joined.text
        assert joined.json()["name"] == "Invite Trip"

        # Repeated clicks/retries are safe and do not duplicate membership.
        repeated = invited.post(f"/api/groups/{group_id}/join")
        assert repeated.status_code == 200, repeated.text
        assert [entry["id"] for entry in invited.get("/api/groups").json()] == [
            group_id
        ]
        assert invited.get(f"/api/groups/{group_id}").status_code == 200
        assert invited.get(f"/api/groups/{group_id}/audit").status_code == 200

        # Joined users still cannot modify bills created by someone else.
        assert (
            invited.delete(
                f"/api/groups/{group_id}/expenses/{owner_expense['id']}"
            ).status_code
            == 403
        )

        # Logging out and back in restores the joined group from the database.
        assert invited.post("/api/auth/logout").status_code == 200
        assert invited.get("/api/groups").status_code == 401
        login = invited.post(
            "/api/auth/login",
            json={"email": OTHER_EMAIL, "password": OTHER_PASSWORD},
        )
        assert login.status_code == 200, login.text
        restored = invited.get("/api/groups").json()
        assert [entry["id"] for entry in restored] == [group_id]

        with app.state.session_factory() as session:
            memberships = session.scalars(select(GroupMembership)).all()
            assert len(memberships) == 1
            assert memberships[0].group_id == group_id
            assert memberships[0].user_id == invited_user["id"]
            assert memberships[0].user_id != owner["id"]

        # A third account still cannot discover or directly access the group.
        with TestClient(app) as outsider:
            _signup(outsider, "outsider@example.com", "another-long-password-99")
            assert outsider.get("/api/groups").json() == []
            assert outsider.get(f"/api/groups/{group_id}").status_code == 403
            assert outsider.get(f"/api/groups/{group_id}/audit").status_code == 403
            assert (
                post_transcript(
                    outsider, group_id, HINGLISH_BILL_TRANSCRIPT, "outsider-bill"
                ).status_code
                == 403
            )
            assert outsider.post("/api/groups/missing/join").status_code == 404


def test_strict_group_isolation_between_unrelated_groups(app):
    with (
        TestClient(app) as a,
        TestClient(app) as b,
        TestClient(app) as c,
        TestClient(app) as d,
    ):
        a_user = _signup(a, "a@example.com", "password-for-a-123")
        b_user = _signup(b, "b@example.com", "password-for-b-123")
        _signup(c, "c@example.com", "password-for-c-123")
        _signup(d, "d@example.com", "password-for-d-123")

        group1 = create_trip_group(a, name="Group 1")
        group1_id = group1["id"]
        assert b.post(f"/api/groups/{group1_id}/join").status_code == 200
        assert c.post(f"/api/groups/{group1_id}/join").status_code == 200
        group1_expense = post_transcript(
            a, group1_id, HINGLISH_BILL_TRANSCRIPT, "group1-a-bill"
        )
        assert group1_expense.status_code == 201, group1_expense.text
        assert group1_expense.json()["expense"]["created_by_user_id"] == a_user["id"]

        group2 = create_trip_group(b, name="Group 2")
        group2_id = group2["id"]
        assert c.post(f"/api/groups/{group2_id}/join").status_code == 200
        assert d.post(f"/api/groups/{group2_id}/join").status_code == 200
        group2_expense_response = post_transcript(
            b, group2_id, HINGLISH_BILL_TRANSCRIPT, "group2-b-bill"
        )
        assert group2_expense_response.status_code == 201, group2_expense_response.text
        group2_expense = group2_expense_response.json()["expense"]
        assert group2_expense["created_by_user_id"] == b_user["id"]

        # A only owns/joined Group 1 and cannot see Group 2 in the list.
        assert [entry["id"] for entry in a.get("/api/groups").json()] == [
            group1_id
        ]

        # A gets 403 for every Group 2 read/write path, even with the UUID.
        assert a.get(f"/api/groups/{group2_id}").status_code == 403
        assert a.get(f"/api/groups/{group2_id}/audit").status_code == 403
        assert (
            post_transcript(
                a, group2_id, HINGLISH_BILL_TRANSCRIPT, "a-group2-blocked-bill"
            ).status_code
            == 403
        )
        assert (
            a.patch(
                f"/api/groups/{group2_id}/expenses/{group2_expense['id']}",
                json={
                    "transcript": HINGLISH_BILL_TRANSCRIPT,
                    "expected_version": 1,
                },
            ).status_code
            == 403
        )
        assert (
            a.delete(
                f"/api/groups/{group2_id}/expenses/{group2_expense['id']}"
            ).status_code
            == 403
        )
        assert a.get("/api/groups/does-not-exist").status_code == 404

        # B and C belong to both groups; D only belongs to Group 2.
        assert {entry["id"] for entry in b.get("/api/groups").json()} == {
            group1_id,
            group2_id,
        }
        assert {entry["id"] for entry in c.get("/api/groups").json()} == {
            group1_id,
            group2_id,
        }
        assert [entry["id"] for entry in d.get("/api/groups").json()] == [
            group2_id
        ]
        assert b.get(f"/api/groups/{group2_id}").status_code == 200
        assert c.get(f"/api/groups/{group2_id}").status_code == 200
        assert d.get(f"/api/groups/{group2_id}").status_code == 200

        # Group 1 stays accessible to A/B/C and is blocked for D.
        assert a.get(f"/api/groups/{group1_id}").status_code == 200
        assert b.get(f"/api/groups/{group1_id}").status_code == 200
        assert c.get(f"/api/groups/{group1_id}").status_code == 200
        assert d.get(f"/api/groups/{group1_id}").status_code == 403
        assert (
            post_transcript(
                d, group1_id, HINGLISH_BILL_TRANSCRIPT, "d-group1-blocked-bill"
            ).status_code
            == 403
        )

        # Group states contain only their own expenses and owners/members.
        group1_state = a.get(f"/api/groups/{group1_id}").json()
        group2_state = b.get(f"/api/groups/{group2_id}").json()
        assert [expense["id"] for expense in group1_state["expenses"]] == [
            group1_expense.json()["expense"]["id"]
        ]
        assert [expense["id"] for expense in group2_state["expenses"]] == [
            group2_expense["id"]
        ]


def test_member_name_suggestions_link_registered_user_to_new_group(app):
    with TestClient(app) as anon:
        assert (
            anon.get("/api/member-suggestions", params={"q": "pri"}).status_code
            == 401
        )

    with (
        TestClient(app) as a,
        TestClient(app) as b,
        TestClient(app) as c,
    ):
        a_user = _signup(
            a,
            "aarav@example.com",
            "password-for-aarav-123",
            name="Aarav Sharma",
        )
        b_user = _signup(
            b,
            "priya.verma@example.com",
            "password-for-priya-123",
            name="Priya Verma",
        )
        c_user = _signup(
            c,
            "other.person@example.com",
            "password-for-other-123",
            name="Other Person",
        )
        assert a_user["name"] == "Aarav Sharma"
        assert b_user["name"] == "Priya Verma"
        assert c_user["name"] == "Other Person"

        suggestions = a.get("/api/member-suggestions", params={"q": "pri"})
        assert suggestions.status_code == 200, suggestions.text
        assert suggestions.json() == [
            {
                "key": f"user:{b_user['id']}",
                "kind": "user",
                "user_id": b_user["id"],
                "name": "Priya Verma",
                "email_hint": "p***@example.com",
                "upi_id": None,
            }
        ]
        # LIKE wildcards are matched literally and email domains are not searchable.
        assert a.get("/api/member-suggestions", params={"q": "%"}).json() == []
        assert a.get("/api/member-suggestions", params={"q": "example.com"}).json() == []
        assert a.get("/api/member-suggestions", params={"q": "   "}).json() == []

        created = a.post(
            "/api/groups",
            json={
                "name": "Office Lunch",
                "members": [
                    {
                        "name": "Priya Verma",
                        "upi_id": "priya@upi",
                        "user_id": b_user["id"],
                    },
                    {"name": "Rahul", "upi_id": "rahul@upi", "user_id": None},
                ],
            },
        )
        assert created.status_code == 201, created.text
        group = created.json()
        assert [member["user_id"] for member in group["members"]] == [
            b_user["id"],
            None,
        ]

        # The linked registered user is added to the group immediately.
        assert [entry["id"] for entry in b.get("/api/groups").json()] == [
            group["id"]
        ]
        assert b.get(f"/api/groups/{group['id']}").status_code == 200
        assert b.get(f"/api/groups/{group['id']}/audit").status_code == 200

        # Anyone else still cannot see or open the new group.
        assert c.get("/api/groups").json() == []
        assert c.get(f"/api/groups/{group['id']}").status_code == 403

        # Contacts from shared groups are suggested too, with their UPI ID.
        contact_results = a.get(
            "/api/member-suggestions", params={"q": "rahul"}
        ).json()
        assert contact_results == [
            {
                "key": "contact:rahul",
                "kind": "contact",
                "user_id": None,
                "name": "Rahul",
                "email_hint": None,
                "upi_id": "rahul@upi",
            }
        ]
        assert c.get("/api/member-suggestions", params={"q": "rahul"}).json() == []

        with app.state.session_factory() as session:
            memberships = session.scalars(select(GroupMembership)).all()
            assert [(row.group_id, row.user_id) for row in memberships] == [
                (group["id"], b_user["id"])
            ]

        # Unknown or duplicated linked users are rejected without creating a group.
        unknown = a.post(
            "/api/groups",
            json={
                "name": "Broken Group",
                "members": [
                    {"name": "Ghost", "upi_id": None, "user_id": "missing-user"}
                ],
            },
        )
        assert unknown.status_code == 422
        duplicate = a.post(
            "/api/groups",
            json={
                "name": "Duplicate User Group",
                "members": [
                    {
                        "name": "Priya Verma",
                        "upi_id": None,
                        "user_id": b_user["id"],
                    },
                    {
                        "name": "Priya Again",
                        "upi_id": None,
                        "user_id": b_user["id"],
                    },
                ],
            },
        )
        assert duplicate.status_code == 422
        assert {entry["name"] for entry in a.get("/api/groups").json()} == {
            "Office Lunch"
        }


def test_idempotency_keys_are_not_shared_across_users(client: TestClient, app):
    group_id = create_trip_group(client)["id"]
    first = post_transcript(
        client, group_id, HINGLISH_BILL_TRANSCRIPT, "shared-idempotency-key"
    )
    assert first.status_code == 201, first.text

    with TestClient(app) as other:
        _signup(other, OTHER_EMAIL, OTHER_PASSWORD)
        assert other.post(f"/api/groups/{group_id}/join").status_code == 200
        second = post_transcript(
            other, group_id, HINGLISH_BILL_TRANSCRIPT, "shared-idempotency-key"
        )
        assert second.status_code == 409
        assert "different request" in second.json()["detail"]
