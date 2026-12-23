"""Voice transcription, structured expense extraction, and offline fallback.

* Groq Whisper (``whisper-large-v3``) transcribes uploaded audio.
* Gemini Flash (or any OpenAI-compatible model) extracts a ``ParsedExpense``
  using structured output. The LLM is explicitly forbidden from doing any
  arithmetic; backend code validates and computes every total/split.
* When no LLM API key is configured (or ``VOICE_EXTRACTOR_MODE=mock``), a
  deterministic offline Hinglish/English transcript parser is used instead.
  It is ordinary backend code, never an LLM.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any, Protocol

import httpx
from pydantic import ValidationError

from backend.categories import classify_category
from backend.config import Settings
from backend.schemas import ParsedExpense, ParsedItem


class VoiceError(Exception):
    """Base class for voice pipeline failures."""


class VoiceConfigurationError(VoiceError):
    """A required provider API key/model is not configured."""


class VoiceProviderError(VoiceError):
    """A remote transcription/extraction provider failed."""


class ExtractionError(VoiceError):
    """The LLM extractor failed or returned invalid structured output."""


class UnsupportedTranscriptError(VoiceError):
    """The deterministic offline parser could not understand the transcript."""


class Transcriber(Protocol):
    def transcribe(
        self,
        audio: bytes,
        filename: str = "audio.webm",
        content_type: str | None = None,
        *,
        prompt: str | None = None,
        language: str | None = None,
    ) -> str: ...


class ExpenseExtractor(Protocol):
    def extract(
        self,
        transcript: str,
        *,
        member_names: Sequence[str],
        feedback: str | None = None,
    ) -> ParsedExpense: ...


# ---------------------------------------------------------------------------
# Groq Whisper transcription
# ---------------------------------------------------------------------------


class GroqWhisperTranscriber:
    """Transcribe audio with Groq's OpenAI-compatible Whisper endpoint."""

    def __init__(
        self,
        *,
        api_key: str | None,
        model: str = "whisper-large-v3",
        base_url: str = "https://api.groq.com/openai/v1",
        timeout: float = 60.0,
        language: str | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.language = language
        self._transport = transport

    def transcribe(
        self,
        audio: bytes,
        filename: str = "audio.webm",
        content_type: str | None = None,
        *,
        prompt: str | None = None,
        language: str | None = None,
    ) -> str:
        if not self.api_key:
            raise VoiceConfigurationError(
                "GROQ_API_KEY is not configured; audio transcription is unavailable"
            )
        if not audio:
            raise VoiceProviderError("audio payload is empty")

        url = f"{self.base_url}/audio/transcriptions"
        headers = {"Authorization": f"Bearer {self.api_key}"}
        files = {
            "file": (filename or "audio.webm", audio, content_type or "application/octet-stream")
        }
        data = {"model": self.model, "response_format": "json", "temperature": "0"}
        if prompt:
            # Whisper uses this as context: member names and bill vocabulary
            # are spelled consistently instead of being guessed.
            data["prompt"] = prompt
        effective_language = language or self.language
        if effective_language:
            data["language"] = effective_language

        try:
            with httpx.Client(
                timeout=self.timeout, transport=self._transport
            ) as client:
                response = client.post(url, headers=headers, files=files, data=data)
                response.raise_for_status()
                payload = response.json()
        except httpx.HTTPStatusError as exc:
            raise VoiceProviderError(
                f"Groq transcription failed with HTTP {exc.response.status_code}"
            ) from exc
        except httpx.HTTPError as exc:
            raise VoiceProviderError(
                f"Groq transcription request failed: {type(exc).__name__}"
            ) from exc
        except ValueError as exc:
            raise VoiceProviderError("Groq transcription returned invalid JSON") from exc

        text = payload.get("text") if isinstance(payload, dict) else None
        if not isinstance(text, str) or not text.strip():
            raise VoiceProviderError("Groq transcription returned empty text")
        return text.strip()


# ---------------------------------------------------------------------------
# Structured LLM extraction (Gemini Flash / OpenAI-compatible)
# ---------------------------------------------------------------------------

SYSTEM_PROMPT = """You are a strict information-extraction service for a bill-splitting app.
You NEVER perform arithmetic: never add, subtract, multiply, divide, round, or
calculate totals, shares, balances, taxes, or discounts.

Extract only what the speaker explicitly said into the ParsedExpense JSON schema.

Rules:
- All amounts in the output are integer paise (1 rupee = 100 paise). Convert a
  spoken rupee amount to paise by appending two zeros ("1200 rupees" -> 120000).
  Copy item amounts and any explicitly stated grand total; NEVER compute them.
- total_paise: the explicitly stated grand total, or null when no grand total
  was spoken. NEVER derive total_paise by summing items; backend code does that.
- tax_paise / fee_paise / discount_paise: only explicitly spoken adjustment
  amounts (GST, service charge, tip, discount) converted to paise. NEVER compute
  a percentage; if only a percentage was spoken, leave them 0.
- participants: names of people sharing the expense. Include the payer when the
  payer also shares. exclusions: people excluded from the whole bill.
- payers: only when several people paid ("Tinkal paid 800 and Sanskar 400").
  Keep payer_name as the first payer and list every contributor with their
  amount_paise; the amounts must sum to total_paise. NEVER compute the amounts.
- items: each spoken item with its explicitly spoken amount_paise.
  items[].excluded: people excluded only from that item ("Aman didn't have beer").
  items[].payer_override: only when someone other than payer_name paid for that
  item. items[].participants: only when an item is restricted to a subset.
  items[].exact_shares / weights / percentages: only when the speaker gives them
  ("Tinkal 350, baaki equally", "Tinkal pays double", "60/40"). Use at most one
  per item; percentages are integers summing to 100; weights are positive
  integers. Names are keys, values are integers. NEVER compute the resulting
  amounts.
- Prefer exact group member names from the provided member list.
- is_correction: true only when the speaker corrects/replaces an earlier
  expense ("correction", "galat", "badlo", "fix karo"). target_expense_id: an
  explicitly mentioned expense id, otherwise null.
- Never invent people, items, or amounts. Use null for unknown optional fields.
- Respond with JSON only."""


class LlmExpenseExtractor:
    """Structured-output extractor using OpenAI-compatible chat completions.

    Works with Gemini Flash through Google's OpenAI-compatible endpoint or any
    OpenAI-compatible provider. The client can be injected in tests.
    """

    def __init__(
        self,
        *,
        api_key: str | None,
        base_url: str | None,
        model: str | None,
        timeout: float = 45.0,
        client: Any | None = None,
    ) -> None:
        self.api_key = api_key
        self.base_url = base_url
        self.model = model
        self.timeout = timeout
        self._client = client

    def _get_client(self) -> Any:
        if self._client is not None:
            return self._client
        if not self.api_key:
            raise VoiceConfigurationError(
                "No LLM API key configured for structured expense extraction"
            )
        if not self.model:
            raise VoiceConfigurationError("No extractor model configured")
        from openai import OpenAI

        self._client = OpenAI(api_key=self.api_key, base_url=self.base_url, timeout=self.timeout)
        return self._client

    def extract(
        self,
        transcript: str,
        *,
        member_names: Sequence[str],
        feedback: str | None = None,
    ) -> ParsedExpense:
        client = self._get_client()
        if not self.model:
            raise VoiceConfigurationError("No extractor model configured")

        members = ", ".join(member_names)
        user_content = f"Group members: [{members}]\nTranscript: {transcript}"
        if feedback:
            user_content += (
                "\n\nA previous extraction of this transcript failed validation "
                f"with: {feedback}\nRe-extract the bill and fix that problem. "
                "Copy only explicitly spoken amounts; never compute totals."
            )
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_content},
        ]

        try:
            completion = client.chat.completions.parse(
                model=self.model,
                messages=messages,
                response_format=ParsedExpense,
                temperature=0,
            )
            parsed = _extract_parsed_message(completion)
            if parsed is not None:
                return parsed
        except ValidationError as exc:
            raise ExtractionError(
                "LLM returned data that failed ParsedExpense validation"
            ) from exc
        except Exception:
            # Some OpenAI-compatible endpoints do not support json_schema; retry
            # with JSON-object mode and validate deterministically with Pydantic.
            pass

        schema = ParsedExpense.model_json_schema()
        try:
            completion = client.chat.completions.create(
                model=self.model,
                messages=messages
                + [
                    {
                        "role": "user",
                        "content": (
                            "Return ONLY one JSON object matching this JSON schema "
                            f"for ParsedExpense: {schema}"
                        ),
                    }
                ],
                response_format={"type": "json_object"},
                temperature=0,
            )
            message = completion.choices[0].message
            content = getattr(message, "content", None) or ""
            return ParsedExpense.model_validate_json(content)
        except ValidationError as exc:
            raise ExtractionError(
                "LLM returned data that failed ParsedExpense validation"
            ) from exc
        except Exception as exc:
            raise ExtractionError(f"LLM extraction failed: {type(exc).__name__}: {exc}") from exc


def _extract_parsed_message(completion: Any) -> ParsedExpense | None:
    message = completion.choices[0].message
    parsed = getattr(message, "parsed", None)
    if isinstance(parsed, ParsedExpense):
        return parsed
    if isinstance(parsed, dict):
        return ParsedExpense.model_validate(parsed)
    content = getattr(message, "content", None)
    if content:
        return ParsedExpense.model_validate_json(content)
    return None


# ---------------------------------------------------------------------------
# Deterministic offline fallback parser (Hinglish/English)
# ---------------------------------------------------------------------------

_NUMBER = r"(?:\d{1,3}(?:,\d{2,3})+|\d+)(?:\.\d{1,2})?"
_CURRENCY_PREFIX = r"(?:₹\s*|rs\.?\s*|inr\s*)?"
_CURRENCY_SUFFIX = r"(?:\s*(?:rupees?|rupaye?|rs\.?|inr|₹))?"
_CLAUSE_SPLIT_RE = re.compile(r"\.(?!\d)|[;\n]+")
_CORRECTION_RE = re.compile(
    r"\b(?:correction|correct\s+karo|sudhaar|galat|badlo|badal\s+do|fix\s+karo)\b",
    re.IGNORECASE,
)
_CORRECTION_PREFIX_RE = re.compile(
    r"^\s*(?:correction(?:\s+karo)?|sudhaar|fix(?:\s+karo)?)\s*[:\-]?\s*",
    re.IGNORECASE,
)
_UUID_RE = re.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
)
_PARTICIPANT_CUE_RE = re.compile(
    r"\b(?:share|shares|sharing|split|baant|participants?|divide)\b", re.IGNORECASE
)
_NEGATION_CUE_RE = re.compile(
    r"\b(?:exclude|excluded|nahi|nahin|not|without|mat|chhod|chhodo|remove)\b",
    re.IGNORECASE,
)
_BILL_WORD_RE = re.compile(r"\b(?:bill|sab|all|poora|poore|everything)\b", re.IGNORECASE)
_TOTAL_CUE_RE = re.compile(
    rf"\b(?:grand\s+total|total|kul)\b\s*(?:amount|bill)?\s*[:=]?\s*"
    rf"{_CURRENCY_PREFIX}(?P<amount>{_NUMBER}){_CURRENCY_SUFFIX}",
    re.IGNORECASE,
)
_MERCHANT_KEYS = {"merchant", "shop", "restaurant", "vendor", "place", "store"}


def _rupee_token_to_paise(token: str) -> int:
    """Convert a spoken rupee amount token to integer paise (no floats)."""
    raw = token.replace(",", "").strip()
    if "." in raw:
        whole, fraction = raw.split(".", 1)
        if not whole.isdigit() or not fraction.isdigit() or len(fraction) > 2:
            raise ValueError(f"invalid rupee amount: {token!r}")
        if len(fraction) == 1:
            fraction = fraction + "0"
        return int(whole) * 100 + int(fraction)
    if not raw.isdigit():
        raise ValueError(f"invalid rupee amount: {token!r}")
    return int(raw) * 100


def _unique_names(names: Sequence[str]) -> list[str]:
    cleaned: list[str] = []
    seen: set[str] = set()
    for name in names:
        value = " ".join(name.split())
        key = value.casefold()
        if value and key not in seen:
            seen.add(key)
            cleaned.append(value)
    return cleaned


class FallbackExpenseExtractor:
    """Deterministic, rule-based offline extractor for Hinglish transcripts.

    It understands clearly structured utterances such as::

        "Rahul ne 1200 rupees diye. Paneer tikka 400, biryani 500, beer 300.
         Aman ko beer se exclude karo. Rahul, Priya, Aman share karenge."

    Supported cues: ``<Name> paid <amount>`` / ``<Name> ne <amount> diye``,
    explicit ``total ...``, ``merchant: ...``, comma/aur separated items,
    ``<Name> ko <item> se exclude karo`` / ``<Name> ne <item> nahi piya``,
    ``<Name> ko poore bill se exclude karo``, ``... share karenge`` /
    ``split among ...``, and leading ``Correction:`` / ``galat`` markers.
    Unsupported utterances raise ``UnsupportedTranscriptError`` rather than
    guessing.
    """

    def extract(
        self,
        transcript: str,
        *,
        member_names: Sequence[str],
        feedback: str | None = None,
    ) -> ParsedExpense:
        if not isinstance(transcript, str) or not transcript.strip():
            raise UnsupportedTranscriptError("transcript must not be empty")

        original = transcript.strip()
        text = " ".join(original.split())
        is_correction = bool(_CORRECTION_RE.search(text))
        target_match = _UUID_RE.search(text) if is_correction else None
        target_expense_id = target_match.group(0) if target_match else None

        cleaned = _CORRECTION_PREFIX_RE.sub("", text, count=1).strip()
        cleaned = " ".join(_UUID_RE.sub(" ", cleaned).split())
        clauses = [c.strip() for c in _CLAUSE_SPLIT_RE.split(cleaned) if c.strip()]
        if not clauses:
            raise UnsupportedTranscriptError("transcript has no parseable clauses")

        canonical_names = _unique_names(member_names)
        if not canonical_names:
            raise UnsupportedTranscriptError("group has no members")
        name_lookup = {name.casefold(): name for name in canonical_names}
        name_keys = sorted(name_lookup, key=len, reverse=True)
        name_alt = "|".join(re.escape(key) for key in name_keys)

        payer, payer_amount = self._find_payer(clauses, name_alt, name_lookup)
        merchant = self._find_merchant(clauses)

        stated_total: int | None = self._find_total(clauses)
        if stated_total is None:
            stated_total = payer_amount

        raw_items = self._find_items(clauses, payer, name_lookup)
        top_exclusions, item_exclusions = self._find_exclusions(
            clauses, raw_items, name_lookup, name_keys
        )
        participants = self._find_participants(clauses, name_lookup, name_keys)

        items: list[ParsedItem] = []
        for raw_item in raw_items:
            excluded = item_exclusions.get(raw_item["name"], [])
            items.append(
                ParsedItem(
                    name=raw_item["name"],
                    amount_paise=raw_item["amount_paise"],
                    excluded=excluded,
                )
            )

        if items:
            items_sum = sum(item.amount_paise for item in items)
            final_total = stated_total if stated_total is not None else items_sum
        else:
            if stated_total is None:
                raise UnsupportedTranscriptError("could not determine the total amount")
            final_total = stated_total

        try:
            return ParsedExpense(
                payer_name=payer,
                merchant=merchant,
                total_paise=final_total,
                participants=participants,
                exclusions=top_exclusions,
                items=items,
                is_correction=is_correction,
                target_expense_id=target_expense_id,
                category=classify_category(original, merchant),
            )
        except ValidationError as exc:
            raise UnsupportedTranscriptError(
                f"transcript could not be validated: {exc.errors()[0].get('msg', 'invalid')}"
            ) from exc

    def _find_payer(
        self,
        clauses: Sequence[str],
        name_alt: str,
        name_lookup: dict[str, str],
    ) -> tuple[str, int | None]:
        by_pattern = re.compile(
            rf"\b(?:paid\s+by|payer(?:\s+is|\s*:)?)\s+(?P<name>{name_alt})\b",
            re.IGNORECASE,
        )
        before_cue = re.compile(
            rf"(?<!\w)(?P<name>{name_alt})(?!\w)\s+(?:ne\s+)?[^:]*?"
            rf"\b(?:paid|pay\s+kiya|pay\s+ki|diye|diya|bhare|bhara)\b",
            re.IGNORECASE,
        )
        amount_re = re.compile(
            rf"{_CURRENCY_PREFIX}(?P<amount>{_NUMBER}){_CURRENCY_SUFFIX}", re.IGNORECASE
        )

        for clause in clauses:
            head = clause.split(":", 1)[0]
            match = by_pattern.search(head)
            if match is None:
                match = before_cue.search(head)
            if match is None:
                continue
            payer_key = match.group("name").casefold()
            payer = name_lookup[payer_key]
            amount_match = amount_re.search(head)
            amount = (
                _rupee_token_to_paise(amount_match.group("amount"))
                if amount_match is not None
                else None
            )
            return payer, amount

        raise UnsupportedTranscriptError("could not determine who paid")

    def _find_merchant(self, clauses: Sequence[str]) -> str | None:
        for clause in clauses:
            if ":" not in clause:
                continue
            head, tail = clause.split(":", 1)
            if head.strip().casefold() in _MERCHANT_KEYS:
                merchant = tail.split(",", 1)[0].strip()
                if merchant:
                    return merchant
        return None

    def _find_total(self, clauses: Sequence[str]) -> int | None:
        for clause in clauses:
            match = _TOTAL_CUE_RE.search(clause)
            if match is not None:
                return _rupee_token_to_paise(match.group("amount"))
        return None

    def _find_items(
        self,
        clauses: Sequence[str],
        payer: str,
        name_lookup: dict[str, str],
    ) -> list[dict[str, Any]]:
        item_re = re.compile(
            rf"^(?P<name>[A-Za-z][A-Za-z &'\-]*?)\s+{_CURRENCY_PREFIX}"
            rf"(?P<amount>{_NUMBER}){_CURRENCY_SUFFIX}$",
            re.IGNORECASE,
        )
        payment_cue = re.compile(
            r"\b(?:paid|pay\s+kiya|pay\s+ki|diye|diya|bhare|bhara|payer)\b",
            re.IGNORECASE,
        )
        items: list[dict[str, Any]] = []

        for clause in clauses:
            if ":" in clause:
                head, candidate = clause.split(":", 1)
                head_key = head.strip().casefold()
                if head_key in _MERCHANT_KEYS:
                    continue
                if _TOTAL_CUE_RE.search(clause) and not _PARTICIPANT_CUE_RE.search(candidate):
                    # A total clause has no itemized list unless it also names items.
                    if not re.search(r"[A-Za-z]\s+\d", candidate):
                        continue
            else:
                head, candidate = clause, clause
                if payment_cue.search(head) or _TOTAL_CUE_RE.search(head):
                    continue

            if (
                _PARTICIPANT_CUE_RE.search(candidate)
                or _NEGATION_CUE_RE.search(candidate)
                or _TOTAL_CUE_RE.search(candidate)
            ):
                continue
            if not re.search(r"\d", candidate):
                continue

            segments = [
                seg.strip()
                for seg in re.split(r",|\s+(?:aur|and)\s+", candidate, flags=re.IGNORECASE)
                if seg.strip()
            ]
            for segment in segments:
                match = item_re.match(segment)
                if match is None:
                    raise UnsupportedTranscriptError(
                        f"could not parse item or clause: {segment!r}"
                    )
                name = match.group("name").strip()
                items.append(
                    {
                        "name": name,
                        "amount_paise": _rupee_token_to_paise(match.group("amount")),
                    }
                )
        return items

    def _find_exclusions(
        self,
        clauses: Sequence[str],
        raw_items: Sequence[dict[str, Any]],
        name_lookup: dict[str, str],
        name_keys: Sequence[str],
    ) -> tuple[list[str], dict[str, list[str]]]:
        top_exclusions: list[str] = []
        item_exclusions: dict[str, list[str]] = {}

        for clause in clauses:
            lower = clause.casefold()
            if not _NEGATION_CUE_RE.search(lower):
                continue
            names_here = self._mentioned_names(lower, name_lookup, name_keys)
            if not names_here:
                continue

            matching_items = [
                item["name"]
                for item in raw_items
                if re.search(rf"(?<!\w){re.escape(item['name'].casefold())}(?!\w)", lower)
            ]
            if matching_items:
                for item_name in matching_items:
                    item_exclusions.setdefault(item_name, [])
                    for name in names_here:
                        if name not in item_exclusions[item_name]:
                            item_exclusions[item_name].append(name)
            elif _BILL_WORD_RE.search(lower):
                for name in names_here:
                    if name not in top_exclusions:
                        top_exclusions.append(name)
            else:
                raise UnsupportedTranscriptError(
                    f"exclusion clause must name an item or the whole bill: {clause!r}"
                )

        return top_exclusions, item_exclusions

    def _find_participants(
        self,
        clauses: Sequence[str],
        name_lookup: dict[str, str],
        name_keys: Sequence[str],
    ) -> list[str]:
        found: set[str] = set()
        for clause in clauses:
            lower = clause.casefold()
            if not _PARTICIPANT_CUE_RE.search(lower):
                continue
            for name in self._mentioned_names(lower, name_lookup, name_keys):
                found.add(name)
        if not found:
            raise UnsupportedTranscriptError("could not determine the participants")
        # Deterministic group-member order.
        return [name for name in _unique_names(list(name_lookup.values())) if name in found]

    @staticmethod
    def _mentioned_names(
        lower_text: str, name_lookup: dict[str, str], name_keys: Sequence[str]
    ) -> list[str]:
        hits: list[tuple[int, str]] = []
        for key in name_keys:
            match = re.search(rf"(?<!\w){re.escape(key)}(?!\w)", lower_text)
            if match is not None:
                hits.append((match.start(), name_lookup[key]))
        hits.sort(key=lambda pair: pair[0])
        return [name for _, name in hits]


# ---------------------------------------------------------------------------
# Factories
# ---------------------------------------------------------------------------


def build_transcriber(settings: Settings) -> Transcriber:
    return GroqWhisperTranscriber(
        api_key=settings.groq_api_key,
        model=settings.groq_whisper_model,
        base_url=settings.groq_base_url,
        language=settings.whisper_language,
    )


def build_extractor(settings: Settings) -> ExpenseExtractor:
    mode = (settings.extractor_mode or "auto").strip().lower()
    if mode == "mock":
        return FallbackExpenseExtractor()
    if mode not in {"auto", "llm"}:
        raise ValueError("VOICE_EXTRACTOR_MODE must be one of: auto, llm, mock")
    if settings.extractor_api_key:
        return LlmExpenseExtractor(
            api_key=settings.extractor_api_key,
            base_url=settings.extractor_base_url,
            model=settings.extractor_model,
        )
    if mode == "llm":
        raise ValueError("VOICE_EXTRACTOR_MODE=llm requires an extractor API key")
    return FallbackExpenseExtractor()
