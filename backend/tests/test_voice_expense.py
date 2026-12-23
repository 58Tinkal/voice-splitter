"""Integration tests for the FastAPI voice-expense flow.

Uses the deterministic offline Hinglish extractor (no network/API keys), mock
audio transcripts, and a real SQLite file per test.
"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from backend.config import Settings
from backend.main import create_app
from backend.schemas import ParsedExpense, VoiceExpenseResponse
from backend.tests.conftest import (
    HINGLISH_BILL_TRANSCRIPT,
    TEST_EMAIL,
    TEST_PASSWORD,
    create_trip_group,
    post_transcript,
)

CORRECTION_TRANSCRIPT = (
    "Correction: Rahul ne 1250 rupees diye. Paneer tikka 400, biryani 500, beer 350. "
    "Aman ko beer se exclude karo. Rahul, Priya, Aman share karenge."
)


def _balances_by_name(body: dict) -> dict[str, int]:
    return {row["name"]: row["balance_paise"] for row in body["balances"]}


def _settlements_by_debtor(body: dict) -> dict[str, dict]:
    return {row["from_name"]: row for row in body["settlements"]}


def test_hinglish_voice_expense_item_exclusion_and_upi_links(client: TestClient):
    group = create_trip_group(client)
    group_id = group["id"]

    response = post_transcript(client, group_id, HINGLISH_BILL_TRANSCRIPT, "key-1")

    assert response.status_code == 201, response.text
    body = response.json()
    VoiceExpenseResponse.model_validate(body)  # response matches documented schema

    expense = body["expense"]
    assert expense["group_id"] == group_id
    assert expense["merchant"] is None
    assert expense["total_paise"] == 120_000
    assert expense["payer_name"] == "Rahul"
    assert expense["version"] == 1
    assert expense["is_correction"] is False
    assert expense["corrects_expense_id"] is None
    assert expense["superseded_expense_id"] is None
    assert expense["transcript"] == HINGLISH_BILL_TRANSCRIPT

    items = {item["name"]: item for item in expense["items"]}
    assert list(items) == ["Paneer tikka", "biryani", "beer"]
    assert items["Paneer tikka"]["amount_paise"] == 40_000
    assert items["biryani"]["amount_paise"] == 50_000
    assert items["beer"]["amount_paise"] == 30_000

    # Rotation spreads remainder paise: item 0 -> Aman, item 1 -> Priya & Rahul.
    assert items["Paneer tikka"]["shares"] == {
        "Rahul": 13_333,
        "Priya": 13_333,
        "Aman": 13_334,
    }
    assert items["biryani"]["shares"] == {
        "Rahul": 16_667,
        "Priya": 16_667,
        "Aman": 16_666,
    }
    # Aman is excluded only from beer; Priya and Rahul split it exactly in half.
    assert items["beer"]["shares"] == {"Rahul": 15_000, "Priya": 15_000, "Aman": 0}
    for item in expense["items"]:
        assert sum(item["shares"].values()) == item["amount_paise"]
        assert type(item["amount_paise"]) is int

    assert expense["shares"] == {"Rahul": 45_000, "Priya": 45_000, "Aman": 30_000}
    assert expense["balances"] == {"Rahul": 75_000, "Priya": -45_000, "Aman": -30_000}
    assert sum(expense["shares"].values()) == 120_000
    assert sum(expense["balances"].values()) == 0

    assert _balances_by_name(body) == {
        "Rahul": 75_000,
        "Priya": -45_000,
        "Aman": -30_000,
    }
    assert [row["name"] for row in body["balances"]] == ["Rahul", "Priya", "Aman"]
    assert all(type(row["balance_paise"]) is int for row in body["balances"])

    settlements = _settlements_by_debtor(body)
    assert list(settlements) == ["Aman", "Priya"]
    assert settlements["Aman"] == {
        "from_member_id": next(m["id"] for m in group["members"] if m["name"] == "Aman"),
        "from_name": "Aman",
        "to_member_id": next(m["id"] for m in group["members"] if m["name"] == "Rahul"),
        "to_name": "Rahul",
        "to_upi_id": "rahul@upi",
        "amount_paise": 30_000,
        "amount_rupees": "300.00",
        "upi_link": "upi://pay?pa=rahul@upi&am=300.00&cu=INR",
    }
    assert settlements["Priya"] == {
        "from_member_id": next(m["id"] for m in group["members"] if m["name"] == "Priya"),
        "from_name": "Priya",
        "to_member_id": next(m["id"] for m in group["members"] if m["name"] == "Rahul"),
        "to_name": "Rahul",
        "to_upi_id": "rahul@upi",
        "amount_paise": 45_000,
        "amount_rupees": "450.00",
        "upi_link": "upi://pay?pa=rahul@upi&am=450.00&cu=INR",
    }

    # The persisted group state matches the response.
    state = client.get(f"/api/groups/{group_id}").json()
    assert _balances_by_name(state) == _balances_by_name(body)
    assert state["settlements"] == body["settlements"]
    assert len(state["expenses"]) == 1
    assert state["expenses"][0]["id"] == expense["id"]
    assert state["expenses"][0]["is_active"] is True


def test_idempotent_retry_replays_and_conflicting_reuse_is_rejected(client: TestClient):
    group_id = create_trip_group(client)["id"]
    transcript = (
        "Rahul paid 900 rupees. Paneer tikka 400, biryani 500. "
        "Rahul, Priya, Aman share karenge."
    )

    first = post_transcript(client, group_id, transcript, "retry-key-1")
    assert first.status_code == 201, first.text
    first_body = first.json()
    assert first.headers.get("Idempotency-Replayed") is None
    assert first_body["expense"]["total_paise"] == 90_000
    assert first_body["expense"]["shares"] == {
        "Rahul": 30_000,
        "Priya": 30_000,
        "Aman": 30_000,
    }
    assert first_body["expense"]["balances"] == {
        "Rahul": 60_000,
        "Priya": -30_000,
        "Aman": -30_000,
    }

    retry = post_transcript(client, group_id, transcript, "retry-key-1")
    assert retry.status_code == 201
    assert retry.headers.get("Idempotency-Replayed") == "true"
    assert retry.json() == first_body

    conflict = post_transcript(
        client, group_id, transcript + " Extra line.", "retry-key-1"
    )
    assert conflict.status_code == 409
    assert "different request" in conflict.json()["detail"]

    state = client.get(f"/api/groups/{group_id}").json()
    assert len(state["expenses"]) == 1
    audit = client.get(f"/api/groups/{group_id}/audit").json()
    assert len(audit) == 1
    assert audit[0]["action"] == "expense_created"


def test_voice_correction_supersedes_old_expense_and_preserves_history(client: TestClient):
    group = create_trip_group(client)
    group_id = group["id"]

    original = post_transcript(client, group_id, HINGLISH_BILL_TRANSCRIPT, "orig-key")
    assert original.status_code == 201, original.text
    old_expense = original.json()["expense"]

    corrected = post_transcript(client, group_id, CORRECTION_TRANSCRIPT, "fix-key-1")
    assert corrected.status_code == 201, corrected.text
    corrected_body = corrected.json()
    VoiceExpenseResponse.model_validate(corrected_body)
    new_expense = corrected_body["expense"]

    assert new_expense["id"] != old_expense["id"]
    assert new_expense["total_paise"] == 125_000
    assert new_expense["payer_name"] == "Rahul"
    assert new_expense["version"] == 2
    assert new_expense["is_correction"] is True
    assert new_expense["corrects_expense_id"] == old_expense["id"]
    assert new_expense["superseded_expense_id"] is None
    assert new_expense["transcript"] == CORRECTION_TRANSCRIPT

    items = {item["name"]: item for item in new_expense["items"]}
    assert items["beer"]["amount_paise"] == 35_000
    assert items["beer"]["shares"] == {"Rahul": 17_500, "Priya": 17_500, "Aman": 0}
    assert new_expense["shares"] == {"Rahul": 47_500, "Priya": 47_500, "Aman": 30_000}
    assert new_expense["balances"] == {
        "Rahul": 77_500,
        "Priya": -47_500,
        "Aman": -30_000,
    }

    # Running group balances exclude the superseded expense entirely.
    assert _balances_by_name(corrected_body) == {
        "Rahul": 77_500,
        "Priya": -47_500,
        "Aman": -30_000,
    }
    settlements = _settlements_by_debtor(corrected_body)
    assert settlements["Priya"]["amount_paise"] == 47_500
    assert settlements["Priya"]["upi_link"] == "upi://pay?pa=rahul@upi&am=475.00&cu=INR"
    assert settlements["Aman"]["amount_paise"] == 30_000
    assert settlements["Aman"]["upi_link"] == "upi://pay?pa=rahul@upi&am=300.00&cu=INR"

    state = client.get(f"/api/groups/{group_id}").json()
    expenses = {expense["id"]: expense for expense in state["expenses"]}
    assert len(expenses) == 2
    assert expenses[old_expense["id"]]["is_active"] is False
    assert expenses[old_expense["id"]]["superseded_by_id"] == new_expense["id"]
    assert expenses[old_expense["id"]]["version"] == 1
    assert expenses[new_expense["id"]]["is_active"] is True
    assert expenses[new_expense["id"]]["corrects_expense_id"] == old_expense["id"]
    assert _balances_by_name(state) == _balances_by_name(corrected_body)

    audit = client.get(f"/api/groups/{group_id}/audit").json()
    assert [entry["action"] for entry in audit] == ["expense_created", "expense_corrected"]
    created_log, corrected_log = audit
    assert created_log["expense_id"] == old_expense["id"]
    assert created_log["old_values"] is None
    assert created_log["new_values"]["total_paise"] == 120_000
    assert corrected_log["expense_id"] == new_expense["id"]
    assert corrected_log["target_expense_id"] == old_expense["id"]
    assert corrected_log["transcript"] == CORRECTION_TRANSCRIPT
    assert corrected_log["old_values"]["total_paise"] == 120_000
    assert corrected_log["old_values"]["is_active"] is False
    assert corrected_log["old_values"]["superseded_by_id"] == new_expense["id"]
    assert corrected_log["new_values"]["total_paise"] == 125_000
    assert corrected_log["new_values"]["version"] == 2
    assert corrected_log["new_values"]["is_active"] is True
    assert corrected_log["new_values"]["shares"] == {
        member["id"]: amount
        for member, amount in zip(group["members"], [47_500, 47_500, 30_000])
    }

    # Retrying the correction with the same key/payload must not create v3.
    replay = post_transcript(client, group_id, CORRECTION_TRANSCRIPT, "fix-key-1")
    assert replay.status_code == 201
    assert replay.headers.get("Idempotency-Replayed") == "true"
    assert replay.json() == corrected_body
    assert len(client.get(f"/api/groups/{group_id}").json()["expenses"]) == 2
    assert len(client.get(f"/api/groups/{group_id}/audit").json()) == 2

    # A second (non-idempotent) correction versions from the active v2 expense.
    third_transcript = (
        "Correction: Rahul ne 1250 rupees diye. Paneer tikka 400, biryani 500, beer 350. "
        "Rahul, Priya share karenge."
    )
    third = post_transcript(client, group_id, third_transcript, "fix-key-2")
    assert third.status_code == 201, third.text
    third_body = third.json()
    assert third_body["expense"]["version"] == 3
    assert third_body["expense"]["corrects_expense_id"] == new_expense["id"]
    # Aman is no longer a participant; Priya and Rahul split everything 50/50.
    assert third_body["expense"]["shares"] == {"Rahul": 62_500, "Priya": 62_500}
    assert third_body["expense"]["balances"] == {"Rahul": 62_500, "Priya": -62_500}
    assert _balances_by_name(third_body) == {
        "Rahul": 62_500,
        "Priya": -62_500,
        "Aman": 0,
    }
    state_after_third = client.get(f"/api/groups/{group_id}").json()
    active_ids = [e["id"] for e in state_after_third["expenses"] if e["is_active"]]
    assert active_ids == [third_body["expense"]["id"]]
    audit_after_third = client.get(f"/api/groups/{group_id}/audit").json()
    assert [entry["action"] for entry in audit_after_third] == [
        "expense_created",
        "expense_corrected",
        "expense_corrected",
    ]
    assert audit_after_third[-1]["target_expense_id"] == new_expense["id"]


def test_merchant_bill_level_exclusion_and_non_itemized_split(client: TestClient):
    group_id = create_trip_group(client)["id"]
    transcript = (
        "Merchant: Dhaba. Priya paid 1000 rupees. "
        "Rahul, Priya, Aman share karenge. Aman ko poore bill se exclude karo."
    )

    response = post_transcript(client, group_id, transcript, "dhaba-key")
    assert response.status_code == 201, response.text
    body = response.json()
    expense = body["expense"]

    assert expense["merchant"] == "Dhaba"
    assert expense["total_paise"] == 100_000
    assert expense["payer_name"] == "Priya"
    assert len(expense["items"]) == 1
    assert expense["items"][0]["name"] == "Dhaba"
    assert expense["items"][0]["amount_paise"] == 100_000
    assert expense["items"][0]["shares"] == {
        "Rahul": 50_000,
        "Priya": 50_000,
        "Aman": 0,
    }
    assert expense["shares"] == {"Rahul": 50_000, "Priya": 50_000, "Aman": 0}
    assert expense["balances"] == {"Rahul": -50_000, "Priya": 50_000, "Aman": 0}
    assert _balances_by_name(body) == {"Rahul": -50_000, "Priya": 50_000, "Aman": 0}

    settlements = _settlements_by_debtor(body)
    assert list(settlements) == ["Rahul"]
    assert settlements["Rahul"]["to_name"] == "Priya"
    assert settlements["Rahul"]["amount_paise"] == 50_000
    assert settlements["Rahul"]["upi_link"] == "upi://pay?pa=priya@upi&am=500.00&cu=INR"


class _FakeTranscriber:
    def __init__(self, transcript: str) -> None:
        self.transcript = transcript
        self.calls: list[tuple[bytes, str, str | None]] = []
        self.prompts: list[str | None] = []

    def transcribe(
        self,
        audio: bytes,
        filename: str = "audio.webm",
        content_type: str | None = None,
        *,
        prompt: str | None = None,
        language: str | None = None,
    ) -> str:
        self.calls.append((audio, filename, content_type))
        self.prompts.append(prompt)
        return self.transcript


def test_voice_request_logs_latency_fields(client: TestClient, caplog):
    import logging

    group_id = create_trip_group(client)["id"]
    with caplog.at_level(logging.INFO, logger="voice_splitter.voice"):
        response = post_transcript(
            client, group_id, HINGLISH_BILL_TRANSCRIPT, "latency-log-key"
        )
    assert response.status_code == 201, response.text

    messages = [
        record.getMessage()
        for record in caplog.records
        if record.name == "voice_splitter.voice"
    ]
    assert messages
    message = messages[-1]
    assert "voice_request" in message
    assert "whisper_ms=None" in message
    assert "llm_ms=" in message
    assert "fallback_used=True" in message
    assert "clarification_triggered=False" in message


def test_audio_upload_is_transcribed_once_and_replayed_idempotently(tmp_path: Path):
    fake_transcriber = _FakeTranscriber(HINGLISH_BILL_TRANSCRIPT)
    app = create_app(
        Settings(
            database_url=f"sqlite:///{tmp_path / 'audio_test.db'}",
            extractor_mode="mock",
            groq_api_key=None,
        ),
        transcriber=fake_transcriber,
    )

    with TestClient(app) as client:
        signup = client.post(
            "/api/auth/signup",
            json={"email": TEST_EMAIL, "password": TEST_PASSWORD},
        )
        assert signup.status_code == 201, signup.text
        group_id = create_trip_group(client)["id"]
        audio_bytes = b"fake-webm-audio-bytes"

        response = client.post(
            "/api/voice-expense",
            data={"group_id": group_id},
            files={"audio": ("bill.webm", audio_bytes, "audio/webm")},
            headers={"Idempotency-Key": "audio-key-1"},
        )
        assert response.status_code == 201, response.text
        body = response.json()
        assert body["expense"]["transcript"] == HINGLISH_BILL_TRANSCRIPT
        assert body["expense"]["total_paise"] == 120_000
        assert _balances_by_name(body) == {
            "Rahul": 75_000,
            "Priya": -45_000,
            "Aman": -30_000,
        }
        assert len(fake_transcriber.calls) == 1
        assert fake_transcriber.calls[0] == (audio_bytes, "bill.webm", "audio/webm")
        assert fake_transcriber.prompts[0] is not None
        assert "Rahul" in fake_transcriber.prompts[0]

        # Idempotent audio retry: same bytes + same key -> replay, no second call.
        replay = client.post(
            "/api/voice-expense",
            data={"group_id": group_id},
            files={"audio": ("bill.webm", audio_bytes, "audio/webm")},
            headers={"Idempotency-Key": "audio-key-1"},
        )
        assert replay.status_code == 201
        assert replay.headers.get("Idempotency-Replayed") == "true"
        assert replay.json() == body
        assert len(fake_transcriber.calls) == 1

        # Reusing the key with different audio bytes is a conflict.
        conflict = client.post(
            "/api/voice-expense",
            data={"group_id": group_id},
            files={"audio": ("bill.webm", b"different-audio", "audio/webm")},
            headers={"Idempotency-Key": "audio-key-1"},
        )
        assert conflict.status_code == 409
        assert len(fake_transcriber.calls) == 1


def test_audio_without_groq_key_returns_503_and_other_errors_are_validated(
    client: TestClient,
):
    group_id = create_trip_group(client)["id"]

    # Audio with no GROQ_API_KEY configured -> 503, nothing persisted.
    audio_response = client.post(
        "/api/voice-expense",
        data={"group_id": group_id},
        files={"audio": ("bill.webm", b"some-audio", "audio/webm")},
        headers={"Idempotency-Key": "audio-no-key"},
    )
    assert audio_response.status_code == 503
    assert "GROQ_API_KEY" in audio_response.json()["detail"]

    # Missing Idempotency-Key.
    missing_key = client.post(
        "/api/voice-expense",
        json={"group_id": group_id, "transcript": HINGLISH_BILL_TRANSCRIPT},
    )
    assert missing_key.status_code == 400

    # Unknown group.
    unknown_group = post_transcript(client, "no-such-group", HINGLISH_BILL_TRANSCRIPT, "k1")
    assert unknown_group.status_code == 404

    # Empty transcript.
    empty = post_transcript(client, group_id, "   ", "k2")
    assert empty.status_code == 422

    # Transcript the offline parser cannot understand.
    unsupported = post_transcript(client, group_id, "Hello, kaise ho?", "k3")
    assert unsupported.status_code == 422

    # Both audio and transcript -> rejected.
    both = client.post(
        "/api/voice-expense",
        data={"group_id": group_id, "transcript": HINGLISH_BILL_TRANSCRIPT},
        files={"audio": ("bill.webm", b"some-audio", "audio/webm")},
        headers={"Idempotency-Key": "k4"},
    )
    assert both.status_code == 422

    # Explicit total disagrees with itemized sum -> deterministic validation error.
    mismatch_transcript = (
        "Rahul paid 1300 rupees. Paneer tikka 400, biryani 500, beer 300. "
        "Total 1300 rupees. Rahul, Priya, Aman share karenge."
    )
    mismatch = post_transcript(client, group_id, mismatch_transcript, "k5")
    assert mismatch.status_code == 422
    assert "does not match the sum of item amounts" in mismatch.json()["detail"]

    # Everyone excluded from a positive bill -> 422.
    all_excluded_transcript = (
        "Rahul paid 500 rupees. Rahul, Priya share karenge. "
        "Rahul ko poore bill se exclude karo. Priya ko poore bill se exclude karo."
    )
    all_excluded = post_transcript(client, group_id, all_excluded_transcript, "k6")
    assert all_excluded.status_code == 422
    assert "no eligible participants" in all_excluded.json()["detail"]

    # None of the rejected requests created an expense.
    state = client.get(f"/api/groups/{group_id}").json()
    assert state["expenses"] == []


def test_validation_failure_is_repaired_once_with_feedback(tmp_path: Path):
    invalid = ParsedExpense(
        payer_name="Rahul",
        participants=["Rahul", "Rahu"],
        total_paise=1_000,
    )
    valid = ParsedExpense(
        payer_name="Rahul",
        participants=["Rahul", "Priya"],
        total_paise=1_000,
    )

    class _ScriptedExtractor:
        def __init__(self) -> None:
            self.results = [invalid, valid]
            self.calls: list[dict] = []

        def extract(self, transcript, *, member_names, feedback=None):
            self.calls.append({"transcript": transcript, "feedback": feedback})
            return self.results[len(self.calls) - 1]

    extractor = _ScriptedExtractor()
    app = create_app(
        Settings(
            database_url=f"sqlite:///{tmp_path / 'repair_test.db'}",
            extractor_mode="mock",
        ),
        extractor=extractor,
    )

    with TestClient(app) as client:
        signup = client.post(
            "/api/auth/signup",
            json={"email": TEST_EMAIL, "password": TEST_PASSWORD},
        )
        assert signup.status_code == 201, signup.text
        group_id = create_trip_group(client)["id"]
        response = post_transcript(client, group_id, "Rahul paid 10.", "repair-key-1")
        assert response.status_code == 201, response.text
        assert response.json()["expense"]["total_paise"] == 1_000

    assert len(extractor.calls) == 2
    assert extractor.calls[0]["feedback"] is None
    assert "unknown member 'Rahu'" in extractor.calls[1]["feedback"]
    assert "Did you mean: Rahul" in extractor.calls[1]["feedback"]


def test_failed_validation_returns_transcript_for_correction(tmp_path: Path):
    invalid = ParsedExpense(
        payer_name="Rahul",
        participants=["Rahul", "Rahu"],
        total_paise=1_000,
    )

    class _AlwaysInvalidExtractor:
        def extract(self, transcript, *, member_names, feedback=None):
            return invalid

    app = create_app(
        Settings(
            database_url=f"sqlite:///{tmp_path / 'invalid_test.db'}",
            extractor_mode="mock",
        ),
        extractor=_AlwaysInvalidExtractor(),
    )

    with TestClient(app) as client:
        signup = client.post(
            "/api/auth/signup",
            json={"email": TEST_EMAIL, "password": TEST_PASSWORD},
        )
        assert signup.status_code == 201, signup.text
        group_id = create_trip_group(client)["id"]
        response = post_transcript(
            client, group_id, "Rahul paid 10. Rahu bhi share karega.", "invalid-key-1"
        )
        assert response.status_code == 422, response.text
        body = response.json()
        assert "unknown member 'Rahu'" in body["detail"]
        assert body["transcript"] == "Rahul paid 10. Rahu bhi share karega."


def test_audio_payload_over_two_megabytes_is_rejected(client: TestClient):
    group_id = create_trip_group(client)["id"]
    oversized = b"a" * (2 * 1024 * 1024 + 1)

    response = client.post(
        "/api/voice-expense",
        data={"group_id": group_id},
        files={"audio": ("big.webm", oversized, "audio/webm")},
        headers={"Idempotency-Key": "big-audio-key"},
    )

    assert response.status_code == 413
    assert "2 MB" in response.json()["detail"]


def test_tax_fee_and_discount_are_prorated_in_paise(client: TestClient):
    group = create_trip_group(client)
    group_id = group["id"]
    parsed = ParsedExpense(
        payer_name="Rahul",
        participants=["Rahul", "Priya", "Aman"],
        items=[
            {"name": "paneer", "amount_paise": 40_000},
            {"name": "biryani", "amount_paise": 50_000},
            {"name": "beer", "amount_paise": 30_000},
        ],
        tax_paise=12_000,
        fee_paise=1_000,
        discount_paise=2_000,
    )

    response = client.post(
        f"/api/groups/{group_id}/expenses",
        json={
            "transcript": "Rahul paid. Tax 120, fee 10, discount 20.",
            "parsed": parsed.model_dump(),
        },
        headers={"Idempotency-Key": "adjustment-key-1"},
    )
    assert response.status_code == 201, response.text
    body = response.json()
    expense = body["expense"]
    assert expense["total_paise"] == 131_000
    assert expense["tax_paise"] == 12_000
    assert expense["fee_paise"] == 1_000
    assert expense["discount_paise"] == 2_000
    assert sum(expense["shares"].values()) == 131_000
    assert sum(expense["balances"].values()) == 0
    assert sum(row["balance_paise"] for row in body["balances"]) == 0

    state = client.get(f"/api/groups/{group_id}").json()
    assert state["expenses"][0]["total_paise"] == 131_000


def test_tax_fee_and_discount_are_validated(client: TestClient):
    group_id = create_trip_group(client)["id"]
    base = {
        "payer_name": "Rahul",
        "participants": ["Rahul", "Priya", "Aman"],
        "items": [{"name": "paneer", "amount_paise": 40_000}],
    }
    cases = [
        # The spoken total must already include the adjustments.
        ParsedExpense(**base, total_paise=40_000, tax_paise=5_000),
        # A discount can never exceed the item amounts.
        ParsedExpense(**base, discount_paise=40_001),
        # Adjustments only make sense for itemized bills.
        ParsedExpense(
            payer_name="Rahul",
            participants=["Rahul", "Priya"],
            total_paise=10_000,
            tax_paise=1_000,
        ),
    ]

    for index, parsed in enumerate(cases):
        response = client.post(
            f"/api/groups/{group_id}/expenses",
            json={"transcript": "Rahul paid for a bill.", "parsed": parsed.model_dump()},
            headers={"Idempotency-Key": f"bad-adjustment-{index}"},
        )
        assert response.status_code == 422, response.text
    assert client.get(f"/api/groups/{group_id}").json()["expenses"] == []


def test_multi_payer_expense_credits_each_payer(client: TestClient):
    group_id = create_trip_group(client)["id"]
    parsed = ParsedExpense(
        payer_name="Rahul",
        participants=["Rahul", "Priya", "Aman"],
        payers=[
            {"name": "Rahul", "amount_paise": 80_000},
            {"name": "Priya", "amount_paise": 40_000},
        ],
        items=[{"name": "dinner", "amount_paise": 120_000}],
    )

    response = client.post(
        f"/api/groups/{group_id}/expenses",
        json={"transcript": "Rahul paid 800 and Priya 400 for dinner.", "parsed": parsed.model_dump()},
        headers={"Idempotency-Key": "multi-payer-key-1"},
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert [
        (row["name"], row["amount_paise"]) for row in body["expense"]["payers"]
    ] == [("Rahul", 80_000), ("Priya", 40_000)]
    assert {row["name"]: row["balance_paise"] for row in body["balances"]} == {
        "Rahul": 40_000,
        "Priya": 0,
        "Aman": -40_000,
    }
    assert sum(row["balance_paise"] for row in body["balances"]) == 0

    # The persisted group ledger uses the contributions too.
    state = client.get(f"/api/groups/{group_id}").json()
    assert {row["name"]: row["balance_paise"] for row in state["balances"]} == {
        "Rahul": 40_000,
        "Priya": 0,
        "Aman": -40_000,
    }


def test_multi_payer_contributions_are_validated(client: TestClient):
    group_id = create_trip_group(client)["id"]
    base = {
        "payer_name": "Rahul",
        "participants": ["Rahul", "Priya", "Aman"],
        "items": [{"name": "dinner", "amount_paise": 120_000}],
    }
    cases = [
        # Contributions must sum to the expense total.
        [{"name": "Rahul", "amount_paise": 80_000}],
        # The primary payer must appear in the contributions.
        [
            {"name": "Priya", "amount_paise": 60_000},
            {"name": "Aman", "amount_paise": 60_000},
        ],
        # Duplicate contributors are rejected.
        [
            {"name": "Rahul", "amount_paise": 60_000},
            {"name": "Rahul", "amount_paise": 60_000},
        ],
        # An unknown contributor is rejected.
        [
            {"name": "Ghost", "amount_paise": 120_000},
        ],
    ]

    for index, payers in enumerate(cases):
        parsed = ParsedExpense(**base, payers=payers)
        response = client.post(
            f"/api/groups/{group_id}/expenses",
            json={"transcript": "Multi payer test.", "parsed": parsed.model_dump()},
            headers={"Idempotency-Key": f"bad-multi-payer-{index}"},
        )
        assert response.status_code == 422, (payers, response.text)
    assert client.get(f"/api/groups/{group_id}").json()["expenses"] == []


def test_group_state_returns_etag_and_revalidates(client: TestClient):
    group_id = create_trip_group(client)["id"]

    first = client.get(f"/api/groups/{group_id}")
    assert first.status_code == 200
    etag = first.headers["etag"]
    assert etag.startswith('"') and etag.endswith('"')

    cached = client.get(f"/api/groups/{group_id}", headers={"If-None-Match": etag})
    assert cached.status_code == 304
    assert cached.content == b""
    assert cached.headers["etag"] == etag

    created = post_transcript(
        client, group_id, HINGLISH_BILL_TRANSCRIPT, "etag-bill-1"
    )
    assert created.status_code == 201, created.text

    changed = client.get(f"/api/groups/{group_id}", headers={"If-None-Match": etag})
    assert changed.status_code == 200
    assert changed.headers["etag"] != etag


def test_group_creation_validation(client: TestClient):
    duplicate = client.post(
        "/api/groups",
        json={
            "name": "Dup",
            "members": [{"name": "Rahul"}, {"name": " rahul "}],
        },
    )
    assert duplicate.status_code == 422

    bad_upi = client.post(
        "/api/groups",
        json={"name": "Bad UPI", "members": [{"name": "Rahul", "upi_id": "not-a-upi"}]},
    )
    assert bad_upi.status_code == 422

    empty_members = client.post("/api/groups", json={"name": "Empty", "members": []})
    assert empty_members.status_code == 422
