"""Unit tests for extraction schemas, Whisper client, LLM extractor, fallback."""

from __future__ import annotations

from types import SimpleNamespace

import httpx
import pytest
from pydantic import ValidationError

from backend.expense_service import (
    ExpenseValidationError,
    build_upi_link,
    format_paise_as_rupees,
    prepare_expense,
)
from backend.models import Group, Member
from backend.schemas import ParsedExpense, ParsedItem
from backend.voice import (
    ExtractionError,
    FallbackExpenseExtractor,
    GroqWhisperTranscriber,
    LlmExpenseExtractor,
    UnsupportedTranscriptError,
    VoiceConfigurationError,
    VoiceProviderError,
)


def test_parsed_expense_requires_strict_integer_paise_and_consistent_target():
    parsed = ParsedExpense(
        payer_name="  Rahul  ",
        merchant="  Dhaba  ",
        total_paise=None,
        participants=[" Rahul ", "Priya"],
        exclusions=["Aman"],
        items=[
            {
                "name": " beer ",
                "amount_paise": 30_000,
                "excluded": [" Aman "],
            }
        ],
        is_correction=False,
        target_expense_id=None,
    )
    assert parsed.payer_name == "Rahul"
    assert parsed.merchant == "Dhaba"
    assert parsed.participants == ["Rahul", "Priya"]
    assert parsed.items[0].name == "beer"
    assert parsed.items[0].excluded == ["Aman"]
    assert parsed.total_paise is None

    # Floats, booleans, and strings are not valid paise values.
    for bad_total in (1200.0, 1200.5, True, "1200"):
        with pytest.raises(ValidationError):
            ParsedExpense(payer_name="Rahul", total_paise=bad_total, participants=["Rahul"])
    with pytest.raises(ValidationError):
        ParsedExpense(
            payer_name="Rahul",
            total_paise=120_000,
            participants=["Rahul"],
            items=[{"name": "beer", "amount_paise": 300.0}],
        )
    with pytest.raises(ValidationError):
        ParsedExpense(
            payer_name="Rahul",
            total_paise=100,
            participants=["Rahul"],
            items=[{"name": "beer", "amount_paise": -1}],
        )

    # target_expense_id is only valid for corrections.
    with pytest.raises(ValidationError):
        ParsedExpense(
            payer_name="Rahul",
            total_paise=100,
            participants=["Rahul"],
            is_correction=False,
            target_expense_id="exp-1",
        )
    correction = ParsedExpense(
        payer_name="Rahul",
        total_paise=100,
        participants=["Rahul"],
        is_correction=True,
        target_expense_id=" exp-1 ",
    )
    assert correction.target_expense_id == "exp-1"

    # Participants cannot be empty.
    with pytest.raises(ValidationError):
        ParsedExpense(payer_name="Rahul", total_paise=100, participants=[])


def test_upi_link_uses_integer_paise_formatting_without_floats():
    assert format_paise_as_rupees(0) == "0.00"
    assert format_paise_as_rupees(5) == "0.05"
    assert format_paise_as_rupees(30_000) == "300.00"
    assert format_paise_as_rupees(30_001) == "300.01"
    assert format_paise_as_rupees(9_007_199_254_740_993) == "90071992547409.93"
    assert build_upi_link("rahul@upi", 30_000) == (
        "upi://pay?pa=rahul@upi&am=300.00&cu=INR"
    )
    assert build_upi_link(None, 30_000) is None
    with pytest.raises(ValueError):
        format_paise_as_rupees(100.5)  # type: ignore[arg-type]


def test_groq_transcriber_sends_whisper_large_v3_request():
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["method"] = request.method
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("authorization")
        captured["content_type"] = request.headers.get("content-type")
        captured["body"] = request.read()
        return httpx.Response(200, json={"text": " Rahul ne 100 rupees diye "})

    transcriber = GroqWhisperTranscriber(
        api_key="gsk-test-secret",
        model="whisper-large-v3",
        base_url="https://api.groq.com/openai/v1",
        transport=httpx.MockTransport(handler),
    )
    text = transcriber.transcribe(
        b"RIFF-audio-bytes",
        filename="bill.webm",
        content_type="audio/webm",
        prompt="Group members: Rahul, Priya.",
        language="hi",
    )

    assert text == "Rahul ne 100 rupees diye"
    assert captured["method"] == "POST"
    assert captured["url"] == "https://api.groq.com/openai/v1/audio/transcriptions"
    assert captured["auth"] == "Bearer gsk-test-secret"
    assert str(captured["content_type"]).startswith("multipart/form-data")
    body = captured["body"]
    assert isinstance(body, bytes)
    assert b'name="model"' in body
    assert b"whisper-large-v3" in body
    assert b'filename="bill.webm"' in body
    assert b"RIFF-audio-bytes" in body
    assert b'name="prompt"' in body
    assert b"Group members: Rahul, Priya." in body
    assert b'name="language"' in body
    assert b'name="temperature"' in body
    assert b"\r\nhi\r\n" in body


def test_parsed_item_rejects_multiple_share_modes():
    with pytest.raises(ValidationError):
        ParsedItem(
            name="dinner",
            amount_paise=100,
            weights={"alice": 1},
            percentages={"alice": 100},
        )
    with pytest.raises(ValidationError):
        ParsedItem(name="dinner", amount_paise=100, exact_shares={"alice": 100.5})  # type: ignore[dict-item]


def test_unknown_member_error_suggests_close_group_member_names():
    group = Group(name="Trip")
    group.members = [
        Member(name="Rahul", name_key="rahul", sort_order=0),
        Member(name="Priya", name_key="priya", sort_order=1),
    ]
    parsed = ParsedExpense(
        payer_name="Rahul",
        participants=["Rahul", "Prya"],
        total_paise=10_000,
    )

    with pytest.raises(ExpenseValidationError) as exc_info:
        prepare_expense(group, parsed)

    message = str(exc_info.value)
    assert "unknown member 'Prya' in participants" in message
    assert "Did you mean: Priya" in message


def test_groq_transcriber_configuration_and_provider_errors():
    with pytest.raises(VoiceConfigurationError):
        GroqWhisperTranscriber(api_key=None).transcribe(b"audio")

    def server_error(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": "boom"})

    failing = GroqWhisperTranscriber(
        api_key="gsk-test-secret", transport=httpx.MockTransport(server_error)
    )
    with pytest.raises(VoiceProviderError) as exc_info:
        failing.transcribe(b"audio")
    assert "HTTP 500" in str(exc_info.value)
    assert "gsk-test-secret" not in str(exc_info.value)

    def empty_response(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"text": "   "})

    empty = GroqWhisperTranscriber(
        api_key="gsk-test-secret", transport=httpx.MockTransport(empty_response)
    )
    with pytest.raises(VoiceProviderError):
        empty.transcribe(b"audio")

    with pytest.raises(VoiceProviderError):
        GroqWhisperTranscriber(
            api_key="gsk-test-secret", transport=httpx.MockTransport(server_error)
        ).transcribe(b"")


class _FakeCompletions:
    def __init__(self, *, parsed=None, fail_parse=False, fallback_content=None):
        self.parsed = parsed
        self.fail_parse = fail_parse
        self.fallback_content = fallback_content
        self.parse_kwargs: dict | None = None
        self.create_kwargs: dict | None = None

    def parse(self, **kwargs):
        self.parse_kwargs = kwargs
        if self.fail_parse:
            raise RuntimeError("json_schema response_format unsupported")
        message = SimpleNamespace(parsed=self.parsed, content=None)
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])

    def create(self, **kwargs):
        self.create_kwargs = kwargs
        message = SimpleNamespace(parsed=None, content=self.fallback_content)
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])


class _FakeOpenAIClient:
    def __init__(self, completions: _FakeCompletions) -> None:
        self.chat = SimpleNamespace(completions=completions)


def test_llm_extractor_uses_structured_output_and_forbids_llm_arithmetic():
    expected = ParsedExpense(
        payer_name="Rahul",
        merchant="Dhaba",
        total_paise=None,
        participants=["Rahul", "Priya"],
        items=[ParsedItem(name="paneer", amount_paise=40_000)],
    )
    completions = _FakeCompletions(parsed=expected)
    extractor = LlmExpenseExtractor(
        api_key="test-key",
        base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
        model="gemini-2.5-flash",
        client=_FakeOpenAIClient(completions),
    )
    transcript = "Rahul ne 400 rupees diye. Paneer 400. Rahul, Priya share karenge."

    result = extractor.extract(transcript, member_names=["Rahul", "Priya"])

    assert result == expected
    assert completions.parse_kwargs is not None
    kwargs = completions.parse_kwargs
    assert kwargs["model"] == "gemini-2.5-flash"
    assert kwargs["response_format"] is ParsedExpense
    assert kwargs["temperature"] == 0
    system_message = kwargs["messages"][0]["content"]
    assert "NEVER perform arithmetic" in system_message
    assert "NEVER derive total_paise by summing items" in system_message
    user_message = kwargs["messages"][1]["content"]
    assert "Rahul, Priya" in user_message
    assert transcript in user_message
    assert completions.create_kwargs is None


def test_llm_extractor_includes_validation_feedback_when_repairing():
    expected = ParsedExpense(
        payer_name="Rahul", total_paise=10_000, participants=["Rahul"]
    )
    completions = _FakeCompletions(parsed=expected)
    extractor = LlmExpenseExtractor(
        api_key="test-key",
        base_url="https://example.invalid/v1",
        model="gemini-2.5-flash",
        client=_FakeOpenAIClient(completions),
    )

    result = extractor.extract(
        "Rahul paid 100.",
        member_names=["Rahul", "Priya"],
        feedback="unknown member 'Prya' in participants. Did you mean: Priya?",
    )

    assert result == expected
    user_message = completions.parse_kwargs["messages"][1]["content"]
    assert "unknown member 'Prya'" in user_message
    assert "Re-extract the bill" in user_message
    assert "never compute totals" in user_message


def test_llm_extractor_falls_back_to_json_object_mode_for_compatible_providers():
    expected = ParsedExpense(
        payer_name="Rahul",
        total_paise=50_000,
        participants=["Rahul", "Priya"],
        is_correction=True,
        target_expense_id="exp-123",
    )
    completions = _FakeCompletions(
        fail_parse=True, fallback_content=expected.model_dump_json()
    )
    extractor = LlmExpenseExtractor(
        api_key="test-key",
        base_url="https://example.invalid/v1",
        model="gemini-2.5-flash",
        client=_FakeOpenAIClient(completions),
    )

    result = extractor.extract("Correction: Rahul paid 500.", member_names=["Rahul", "Priya"])

    assert result == expected
    assert completions.create_kwargs is not None
    assert completions.create_kwargs["response_format"] == {"type": "json_object"}
    assert "ParsedExpense" in completions.create_kwargs["messages"][-1]["content"]


def test_llm_extractor_rejects_float_money_in_llm_output():
    bad_json = (
        '{"payer_name": "Rahul", "merchant": null, "total_paise": 500.5, '
        '"participants": ["Rahul"], "exclusions": [], "items": [], '
        '"is_correction": false, "target_expense_id": null}'
    )
    completions = _FakeCompletions(fail_parse=True, fallback_content=bad_json)
    extractor = LlmExpenseExtractor(
        api_key="test-key",
        base_url=None,
        model="gemini-2.5-flash",
        client=_FakeOpenAIClient(completions),
    )
    with pytest.raises(ExtractionError):
        extractor.extract("Rahul paid 500.50", member_names=["Rahul"])


def test_fallback_parser_handles_negation_merchant_and_correction_target():
    extractor = FallbackExpenseExtractor()
    transcript = (
        "Merchant: Dhaba. Rahul paid 1200 rupees. Paneer tikka 400, biryani 500, beer 300. "
        "Aman ne beer nahi piya. Rahul, Priya, Aman share karenge."
    )
    parsed = extractor.extract(transcript, member_names=["Rahul", "Priya", "Aman"])
    assert parsed.merchant == "Dhaba"
    assert parsed.total_paise == 120_000
    assert parsed.payer_name == "Rahul"
    assert parsed.participants == ["Rahul", "Priya", "Aman"]
    item_exclusions = {item.name: item.excluded for item in parsed.items}
    assert item_exclusions == {"Paneer tikka": [], "biryani": [], "beer": ["Aman"]}
    assert parsed.exclusions == []
    assert parsed.is_correction is False
    assert parsed.target_expense_id is None

    target_id = "123e4567-e89b-12d3-a456-426614174000"
    correction = extractor.extract(
        f"Correction: {target_id} Rahul paid 500 rupees. Rahul, Priya share karenge.",
        member_names=["Rahul", "Priya"],
    )
    assert correction.is_correction is True
    assert correction.target_expense_id == target_id
    assert correction.total_paise == 50_000
    assert correction.participants == ["Rahul", "Priya"]

    with pytest.raises(UnsupportedTranscriptError):
        extractor.extract("Hello, kaise ho?", member_names=["Rahul", "Priya"])
