"""Tests for clarification questions and structured expense confirmation."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from backend.config import Settings
from backend.expense_service import build_clarifications
from backend.main import create_app
from backend.models import Group, Member
from backend.schemas import ParsedExpense, ParsedItem
from backend.tests.conftest import TEST_EMAIL, TEST_PASSWORD, create_trip_group


def _group(names: list[str], *, name: str = "Badminton") -> Group:
    group = Group(name=name)
    group.members = [
        Member(id=f"m{index}", name=member_name, name_key=member_name.casefold(), sort_order=index)
        for index, member_name in enumerate(names)
    ]
    return group


def _option(clarification: dict, option_id: str) -> dict:
    return next(option for option in clarification["options"] if option["id"] == option_id)


def _codes(clarifications: list[dict]) -> list[str]:
    return [row["code"] for row in clarifications]


def _signup(client: TestClient, email: str = TEST_EMAIL, password: str = TEST_PASSWORD):
    response = client.post(
        "/api/auth/signup", json={"email": email, "password": password}
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_total_mismatch_offers_remaining_item_or_item_total():
    parsed = ParsedExpense(
        payer_name="Tinkal Kumar",
        participants=["Tinkal Kumar", "Sanskar", "Dharaya", "Nitin", "Pranav"],
        items=[ParsedItem(name="badminton shoe", amount_paise=5_000)],
        total_paise=100_000,
    )
    clarifications = build_clarifications(_group(["Tinkal Kumar", "Sanskar", "Dharaya", "Nitin", "Pranav"]), parsed)

    assert _codes(clarifications) == ["total_mismatch"]
    question = clarifications[0]
    assert "₹1000.00" in question["question"]
    assert "₹50.00" in question["question"]

    keep = _option(question, "add_remaining_item")
    assert keep["patch"].total_paise == 100_000
    assert sum(item.amount_paise for item in keep["patch"].items) == 100_000
    assert keep["patch"].items[-1].name == "remaining"
    assert keep["patch"].items[-1].amount_paise == 95_000

    use_items = _option(question, "use_items_total")
    assert use_items["patch"].total_paise is None
    assert sum(item.amount_paise for item in use_items["patch"].items) == 5_000

    # A total below the item sum cannot grow an item: only the item total.
    smaller = parsed.model_copy(update={"total_paise": 1_000})
    options = build_clarifications(_group(["Tinkal Kumar", "Sanskar", "Dharaya", "Nitin", "Pranav"]), smaller)[0]["options"]
    assert [option["id"] for option in options] == ["use_items_total"]


def test_item_exclusion_not_in_participants_offers_include_or_drop():
    names = ["Tinkal Kumar", "Sanskar", "Nitin"]
    parsed = ParsedExpense(
        payer_name="Tinkal Kumar",
        participants=["Tinkal Kumar", "Sanskar"],
        items=[ParsedItem(name="badminton shoe", amount_paise=20_000, excluded=["Nitin"])],
        total_paise=20_000,
    )

    clarifications = build_clarifications(_group(names), parsed)

    assert _codes(clarifications) == ["item_exclusion_not_participant:0"]
    question = clarifications[0]
    assert "Nitin" in question["question"]
    include = _option(question, "include_member")
    assert "Nitin" in include["patch"].participants
    drop = _option(question, "drop_exclusion")
    assert drop["patch"].items[0].excluded == []


def test_unknown_names_offer_close_member_replacements():
    parsed = ParsedExpense(
        payer_name="Rahu",
        participants=["Rahul", "Prya"],
        total_paise=1_000,
    )

    clarifications = build_clarifications(
        _group(["Rahul", "Priya", "Aman"], name="Trip"), parsed
    )

    assert _codes(clarifications) == ["unknown_payer", "unknown_participant"]
    assert _option(clarifications[0], "replace_payer")["patch"].payer_name == "Rahul"
    assert _option(clarifications[1], "replace_participants")["patch"].participants == [
        "Rahul",
        "Priya",
    ]


def _create_app_with_extractor(tmp_path: Path, extractor) -> object:
    return create_app(
        Settings(
            database_url=f"sqlite:///{tmp_path / 'clarify_test.db'}",
            extractor_mode="mock",
        ),
        extractor=extractor,
    )


class _InvalidTotalExtractor:
    """Always returns ₹1000 total with a single ₹50 item."""

    def extract(self, transcript, *, member_names, feedback=None):
        return ParsedExpense(
            payer_name="Rahul",
            participants=["Rahul", "Priya", "Aman"],
            items=[ParsedItem(name="badminton shoe", amount_paise=5_000)],
            total_paise=100_000,
        )


def test_voice_error_returns_clarifications_and_confirm_saves_the_patch(tmp_path: Path):
    app = _create_app_with_extractor(tmp_path, _InvalidTotalExtractor())

    with TestClient(app) as client:
        _signup(client)
        group_id = create_trip_group(client)["id"]

        failed = client.post(
            "/api/voice-expense",
            json={"group_id": group_id, "transcript": "We spent 1000. Shoe 50."},
            headers={"Idempotency-Key": "clarify-voice-1"},
        )
        assert failed.status_code == 422, failed.text
        body = failed.json()
        assert body["transcript"] == "We spent 1000. Shoe 50."
        assert _codes(body["clarifications"]) == ["total_mismatch"]

        patch = _option(body["clarifications"][0], "add_remaining_item")["patch"]
        confirmed = client.post(
            "/api/groups/{group_id}/expenses".format(group_id=group_id),
            json={"transcript": body["transcript"], "parsed": patch},
            headers={"Idempotency-Key": "clarify-confirm-1"},
        )
        assert confirmed.status_code == 201, confirmed.text
        result = confirmed.json()
        assert result["expense"]["total_paise"] == 100_000
        assert sum(result["expense"]["shares"].values()) == 100_000
        assert sum(row["balance_paise"] for row in result["balances"]) == 0

        replay = client.post(
            "/api/groups/{group_id}/expenses".format(group_id=group_id),
            json={"transcript": body["transcript"], "parsed": patch},
            headers={"Idempotency-Key": "clarify-confirm-1"},
        )
        assert replay.status_code == 201
        assert replay.headers.get("Idempotency-Replayed") == "true"
        assert replay.json() == result

        persisted = client.get(f"/api/groups/{group_id}").json()
        assert len(persisted["expenses"]) == 1


class _AnsweringExtractor:
    """Returns an invalid bill unless the clarification answer is in feedback."""

    def __init__(self) -> None:
        self.feedbacks: list[str | None] = []

    def extract(self, transcript, *, member_names, feedback=None):
        self.feedbacks.append(feedback)
        if feedback and "shoes are 200" in feedback:
            return ParsedExpense(
                payer_name="Rahul",
                participants=["Rahul", "Priya", "Aman"],
                items=[
                    ParsedItem(name="court", amount_paise=80_000),
                    ParsedItem(name="shoes", amount_paise=20_000),
                ],
                total_paise=100_000,
            )
        return ParsedExpense(
            payer_name="Rahul",
            participants=["Rahul", "Priya", "Aman"],
            items=[ParsedItem(name="shoes", amount_paise=5_000)],
            total_paise=100_000,
        )


def test_clarify_reinterprets_the_bill_with_the_users_answer(tmp_path: Path):
    extractor = _AnsweringExtractor()
    app = _create_app_with_extractor(tmp_path, extractor)

    with TestClient(app) as client:
        _signup(client)
        group_id = create_trip_group(client)["id"]
        invalid = ParsedExpense(
            payer_name="Rahul",
            participants=["Rahul", "Priya", "Aman"],
            items=[ParsedItem(name="shoes", amount_paise=5_000)],
            total_paise=100_000,
        )

        response = client.post(
            f"/api/groups/{group_id}/clarify",
            json={
                "transcript": "We spent 1000. Shoes 50.",
                "parsed": invalid.model_dump(),
                "answer": "shoes are 200 total",
            },
        )
        assert response.status_code == 200, response.text
        resolved = response.json()["resolved"]
        assert resolved["total_paise"] == 100_000
        assert sum(item["amount_paise"] for item in resolved["items"]) == 100_000
        assert "shoes are 200" in extractor.feedbacks[-1]
        assert "failed validation" in extractor.feedbacks[-1]


def test_clarify_asks_again_when_the_answer_does_not_help(tmp_path: Path):
    app = _create_app_with_extractor(tmp_path, _InvalidTotalExtractor())

    with TestClient(app) as client:
        _signup(client)
        group_id = create_trip_group(client)["id"]
        invalid = ParsedExpense(
            payer_name="Rahul",
            participants=["Rahul", "Priya", "Aman"],
            items=[ParsedItem(name="shoes", amount_paise=5_000)],
            total_paise=100_000,
        )

        response = client.post(
            f"/api/groups/{group_id}/clarify",
            json={
                "transcript": "We spent 1000. Shoes 50.",
                "parsed": invalid.model_dump(),
                "answer": "hmm not sure",
            },
        )
        assert response.status_code == 422, response.text
        assert _codes(response.json()["clarifications"]) == ["total_mismatch"]


class _FakeTranscriber:
    def __init__(self, transcript: str) -> None:
        self.transcript = transcript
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
        self.prompts.append(prompt)
        return self.transcript


def test_transcribe_endpoint_returns_text_and_enforces_group_access(tmp_path: Path):
    transcriber = _FakeTranscriber("Nitin ko include karo")
    app = create_app(
        Settings(
            database_url=f"sqlite:///{tmp_path / 'transcribe_test.db'}",
            extractor_mode="mock",
            groq_api_key=None,
        ),
        transcriber=transcriber,
    )

    with TestClient(app) as client:
        _signup(client)
        group_id = create_trip_group(client)["id"]

        response = client.post(
            "/api/transcribe",
            data={"group_id": group_id},
            files={"audio": ("answer.webm", b"fake-audio", "audio/webm")},
        )
        assert response.status_code == 200, response.text
        assert response.json() == {"transcript": "Nitin ko include karo"}
        assert transcriber.prompts[0] is not None
        assert "Rahul" in transcriber.prompts[0]

        no_audio = client.post("/api/transcribe", data={"group_id": group_id})
        assert no_audio.status_code == 422

        with TestClient(app) as outsider:
            _signup(outsider, "outsider@example.com", "outsider-password-123")
            forbidden = outsider.post(
                "/api/transcribe",
                data={"group_id": group_id},
                files={"audio": ("answer.webm", b"fake-audio", "audio/webm")},
            )
            assert forbidden.status_code == 403
