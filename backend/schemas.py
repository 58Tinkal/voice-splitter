"""Pydantic schemas for LLM extraction and HTTP API payloads.

All money fields are strict integers in paise. Pydantic's ``StrictInt``
rejects floats, strings, and booleans, enforcing the AGENTS.md money rule at
the boundary.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    StrictStr,
    field_validator,
    model_validator,
)

from backend.auth import InvalidEmailError, normalize_email

_UPI_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]+@[A-Za-z0-9.-]+$")


def _clean_text(value: str) -> str:
    return " ".join(value.split())


def _clean_upi_id_value(value: Any) -> Any:
    """Validate an optional UPI ID; blank strings mean "no UPI ID"."""
    if value is None:
        return None
    if isinstance(value, str):
        cleaned = value.strip()
        if not cleaned:
            return None
        if not _UPI_ID_PATTERN.fullmatch(cleaned):
            raise ValueError("upi_id must look like name@bank")
        return cleaned
    return value


def _clean_required_name(value: Any, *, field: str) -> Any:
    if isinstance(value, str):
        cleaned = _clean_text(value)
        if not cleaned:
            raise ValueError(f"{field} must not be empty")
        return cleaned
    return value


def _clean_optional_text(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, str):
        cleaned = _clean_text(value)
        return cleaned or None
    return value


def _clean_name_list(value: Any) -> Any:
    if not isinstance(value, list):
        return value
    cleaned: list[Any] = []
    for item in value:
        if isinstance(item, str):
            name = _clean_text(item)
            if not name:
                raise ValueError("names must not be empty")
            cleaned.append(name)
        else:
            cleaned.append(item)
    return cleaned


# ---------------------------------------------------------------------------
# Structured extraction schema (used as the LLM response_format)
# ---------------------------------------------------------------------------


class ParsedItem(BaseModel):
    """One item extracted from a spoken bill.

    ``amount_paise`` is copied from the spoken item amount, never computed by
    the LLM. ``excluded`` lists people excluded only from this item.
    """

    model_config = ConfigDict(extra="forbid")

    name: StrictStr = Field(min_length=1, max_length=200)
    amount_paise: StrictInt = Field(ge=0)
    excluded: list[StrictStr] = Field(default_factory=list)
    payer_override: StrictStr | None = Field(default=None, max_length=80)
    participants: list[StrictStr] | None = Field(default=None)
    exact_shares: dict[str, StrictInt] | None = None
    weights: dict[str, StrictInt] | None = None
    percentages: dict[str, StrictInt] | None = None

    @field_validator("name")
    @classmethod
    def _clean_item_name(cls, value: str) -> str:
        return _clean_required_name(value, field="item name")

    @field_validator("excluded")
    @classmethod
    def _clean_item_excluded(cls, value: Any) -> Any:
        return _clean_name_list(value)

    @field_validator("payer_override")
    @classmethod
    def _clean_item_payer_override(cls, value: Any) -> Any:
        return _clean_optional_text(value)

    @field_validator("participants")
    @classmethod
    def _clean_item_participants(cls, value: Any) -> Any:
        if value is None:
            return None
        cleaned = _clean_name_list(value)
        if not cleaned:
            raise ValueError("item participants must not be empty when provided")
        return cleaned

    @model_validator(mode="after")
    def _check_single_share_mode(self) -> "ParsedItem":
        modes = [self.exact_shares, self.weights, self.percentages]
        if sum(mode is not None for mode in modes) > 1:
            raise ValueError("use at most one of exact_shares, weights, percentages")
        return self


class ParsedPayer(BaseModel):
    """One person's contribution when several people paid one bill."""

    model_config = ConfigDict(extra="forbid")

    name: StrictStr = Field(min_length=1, max_length=80)
    amount_paise: StrictInt = Field(ge=0)

    @field_validator("name")
    @classmethod
    def _clean_payer_name(cls, value: str) -> str:
        return _clean_required_name(value, field="payer name")


class ParsedExpense(BaseModel):
    """Structured intent extracted from a transcript.

    Fields
    ------
    payer_name:
        Person who paid the bill.
    merchant:
        Optional merchant/place name.
    total_paise:
        Explicitly stated grand total in integer paise, or ``None`` when only
        itemized amounts were spoken. The LLM must NEVER calculate this by
        summing items; the backend derives/validates it deterministically.
    participants:
        Names of people sharing the expense.
    exclusions:
        Names excluded from the whole bill (all items).
    items:
        Itemized amounts and per-item exclusions/payer overrides.
    is_correction:
        True when the transcript corrects/supersedes an earlier expense.
    target_expense_id:
        Optional ID of the expense being corrected (backend chooses the latest
        active expense when omitted).
    """

    model_config = ConfigDict(extra="forbid")

    payer_name: StrictStr = Field(min_length=1, max_length=80)
    merchant: StrictStr | None = Field(default=None, max_length=200)
    total_paise: StrictInt | None = Field(default=None, ge=0)
    tax_paise: StrictInt = Field(default=0, ge=0)
    fee_paise: StrictInt = Field(default=0, ge=0)
    discount_paise: StrictInt = Field(default=0, ge=0)
    participants: list[StrictStr] = Field(min_length=1)
    payers: list[ParsedPayer] | None = None
    exclusions: list[StrictStr] = Field(default_factory=list)
    items: list[ParsedItem] = Field(default_factory=list)
    category: StrictStr | None = Field(default=None, max_length=40)
    is_correction: StrictBool = False
    target_expense_id: StrictStr | None = Field(default=None, max_length=64)

    @field_validator("payer_name")
    @classmethod
    def _clean_payer(cls, value: str) -> str:
        return _clean_required_name(value, field="payer_name")

    @field_validator("merchant")
    @classmethod
    def _clean_merchant(cls, value: Any) -> Any:
        return _clean_optional_text(value)

    @field_validator("participants", "exclusions")
    @classmethod
    def _clean_participant_lists(cls, value: Any) -> Any:
        return _clean_name_list(value)

    @field_validator("target_expense_id")
    @classmethod
    def _clean_target_id(cls, value: Any) -> Any:
        return _clean_optional_text(value)

    @model_validator(mode="after")
    def _check_target_consistency(self) -> "ParsedExpense":
        if self.target_expense_id is not None and not self.is_correction:
            raise ValueError("target_expense_id requires is_correction=true")
        return self


class ClarificationOption(BaseModel):
    """One ready-made answer to a clarification question.

    ``patch`` is a complete corrected ``ParsedExpense`` computed by the backend,
    so the client never calculates money amounts itself.
    """

    id: str
    label: str
    patch: ParsedExpense


class Clarification(BaseModel):
    code: str
    question: str
    options: list[ClarificationOption]


class TranscriptionOut(BaseModel):
    transcript: str


# ---------------------------------------------------------------------------
# API request schemas
# ---------------------------------------------------------------------------


class MemberCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: StrictStr = Field(min_length=1, max_length=80)
    upi_id: StrictStr | None = Field(default=None, max_length=120)
    user_id: StrictStr | None = Field(default=None, max_length=36)

    @field_validator("name")
    @classmethod
    def _clean_member_name(cls, value: str) -> str:
        return _clean_required_name(value, field="member name")

    @field_validator("upi_id")
    @classmethod
    def _clean_upi_id(cls, value: Any) -> Any:
        return _clean_upi_id_value(value)

    @field_validator("user_id")
    @classmethod
    def _clean_user_id(cls, value: Any) -> Any:
        return _clean_optional_text(value)


class MemberUpdate(BaseModel):
    """Add, change, or clear a member's UPI ID (any group member may do this)."""

    model_config = ConfigDict(extra="forbid")

    upi_id: StrictStr | None = Field(default=None, max_length=120)

    @field_validator("upi_id")
    @classmethod
    def _clean_upi_id(cls, value: Any) -> Any:
        return _clean_upi_id_value(value)


class GroupCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: StrictStr = Field(min_length=1, max_length=120)
    members: list[MemberCreate] = Field(min_length=1, max_length=50)

    @field_validator("name")
    @classmethod
    def _clean_group_name(cls, value: str) -> str:
        return _clean_required_name(value, field="group name")

    @model_validator(mode="after")
    def _check_unique_member_names(self) -> "GroupCreate":
        seen: set[str] = set()
        for member in self.members:
            key = member.name.casefold()
            if key in seen:
                raise ValueError(f"duplicate member name: {member.name!r}")
            seen.add(key)
        return self


class AuthSignup(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: StrictStr | None = Field(default=None, max_length=80)
    email: StrictStr = Field(min_length=3, max_length=254)
    password: StrictStr = Field(min_length=8, max_length=128)

    @field_validator("name")
    @classmethod
    def _clean_name(cls, value: Any) -> Any:
        if value is None:
            return None
        return _clean_required_name(value, field="name")

    @field_validator("email")
    @classmethod
    def _clean_email(cls, value: str) -> str:
        try:
            return normalize_email(value)
        except InvalidEmailError as exc:
            raise ValueError("enter a valid email address") from exc

    @field_validator("password")
    @classmethod
    def _check_password(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("password must not be blank")
        return value


class AuthLogin(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: StrictStr = Field(min_length=1, max_length=254)
    password: StrictStr = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def _clean_email(cls, value: str) -> str:
        try:
            return normalize_email(value)
        except InvalidEmailError as exc:
            raise ValueError("enter a valid email address") from exc


class ExpenseUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    transcript: StrictStr = Field(min_length=1, max_length=4000)
    expected_version: StrictInt | None = Field(default=None, ge=1)

    @field_validator("transcript")
    @classmethod
    def _clean_transcript(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("transcript must not be empty")
        return cleaned


class PaymentCreate(BaseModel):
    """A completed settlement payment recorded against outstanding balances."""

    model_config = ConfigDict(extra="forbid")

    from_member_id: StrictStr = Field(min_length=1, max_length=36)
    to_member_id: StrictStr = Field(min_length=1, max_length=36)
    amount_paise: StrictInt = Field(gt=0)
    method: StrictStr = Field(default="external", max_length=16)
    upi_ref: StrictStr | None = Field(default=None, max_length=32)
    note: StrictStr | None = Field(default=None, max_length=200)

    @field_validator("from_member_id", "to_member_id")
    @classmethod
    def _clean_member_id(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("member id must not be empty")
        return cleaned

    @field_validator("method")
    @classmethod
    def _check_method(cls, value: str) -> str:
        if value not in {"upi", "external"}:
            raise ValueError("method must be 'upi' or 'external'")
        return value

    @field_validator("upi_ref")
    @classmethod
    def _check_upi_ref(cls, value: Any) -> Any:
        if value is None:
            return None
        if isinstance(value, str):
            cleaned = value.strip()
            if not cleaned:
                return None
            if not re.fullmatch(r"\d{12}", cleaned):
                raise ValueError("upi_ref must be a 12-digit UTR")
            return cleaned
        return value

    @field_validator("note")
    @classmethod
    def _clean_note(cls, value: Any) -> Any:
        if value is None:
            return None
        if isinstance(value, str):
            cleaned = value.strip()
            return cleaned or None
        return value


class ExpenseConfirm(BaseModel):
    """Save a server-generated clarification patch as a new expense."""

    model_config = ConfigDict(extra="forbid")

    transcript: StrictStr = Field(min_length=1, max_length=4000)
    parsed: ParsedExpense

    @field_validator("transcript")
    @classmethod
    def _clean_transcript(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("transcript must not be empty")
        return cleaned


class ClarifyRequest(BaseModel):
    """A free-form (typed or spoken) answer to a clarification question."""

    model_config = ConfigDict(extra="forbid")

    transcript: StrictStr = Field(min_length=1, max_length=4000)
    parsed: ParsedExpense
    answer: StrictStr = Field(min_length=1, max_length=1000)

    @field_validator("transcript", "answer")
    @classmethod
    def _clean_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("value must not be empty")
        return cleaned


# ---------------------------------------------------------------------------
# API response schemas
# ---------------------------------------------------------------------------


class UserOut(BaseModel):
    id: str
    email: str
    name: str
    created_at: datetime


class SuggestionOut(BaseModel):
    key: str
    kind: str
    user_id: str | None
    name: str
    email_hint: str | None
    upi_id: str | None


class MemberOut(BaseModel):
    id: str
    name: str
    upi_id: str | None
    user_id: str | None = None
    aliases: list[str] = Field(default_factory=list)


class MemberAliasCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    alias: StrictStr = Field(min_length=1, max_length=40)

    @field_validator("alias")
    @classmethod
    def _clean_alias(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if not cleaned:
            raise ValueError("alias must not be empty")
        return cleaned


class GroupOut(BaseModel):
    id: str
    name: str
    members: list[MemberOut]
    created_at: datetime


class BalanceOut(BaseModel):
    member_id: str
    name: str
    upi_id: str | None
    balance_paise: int


class SettlementOut(BaseModel):
    from_member_id: str
    from_name: str
    to_member_id: str
    to_name: str
    to_upi_id: str | None
    amount_paise: int
    amount_rupees: str
    upi_link: str | None


class ItemSplitOut(BaseModel):
    name: str
    amount_paise: int
    payer_id: str
    payer_name: str
    shares: dict[str, int]


class PayerOut(BaseModel):
    member_id: str
    name: str
    amount_paise: int


class ExpenseOut(BaseModel):
    id: str
    group_id: str
    merchant: str | None
    total_paise: int
    tax_paise: int = 0
    fee_paise: int = 0
    discount_paise: int = 0
    payer_id: str
    payer_name: str
    payers: list[PayerOut] = Field(default_factory=list)
    category: str = "Other"
    version: int
    is_correction: bool
    corrects_expense_id: str | None
    superseded_expense_id: str | None
    transcript: str
    items: list[ItemSplitOut]
    shares: dict[str, int]
    balances: dict[str, int]
    created_by_user_id: str | None
    created_at: datetime


class VoiceExpenseResponse(BaseModel):
    expense: ExpenseOut
    balances: list[BalanceOut]
    settlements: list[SettlementOut]


class ExpenseSummaryOut(BaseModel):
    id: str
    merchant: str | None
    total_paise: int
    payer_name: str
    version: int
    is_correction: bool
    corrects_expense_id: str | None
    superseded_by_id: str | None
    is_active: bool
    transcript: str
    category: str = "Other"
    created_by_user_id: str | None
    deleted_at: datetime | None
    created_at: datetime


class PaymentOut(BaseModel):
    id: str
    group_id: str
    from_member_id: str
    from_name: str
    to_member_id: str
    to_name: str
    amount_paise: int
    amount_rupees: str
    method: str
    upi_ref: str | None = None
    note: str | None = None
    created_by_user_id: str | None
    created_by_name: str | None
    created_at: datetime


class CategoryTotalOut(BaseModel):
    category: str
    total_paise: int


class GroupStateResponse(BaseModel):
    id: str
    name: str
    members: list[MemberOut]
    balances: list[BalanceOut]
    settlements: list[SettlementOut]
    payments: list[PaymentOut] = Field(default_factory=list)
    category_totals: list[CategoryTotalOut] = Field(default_factory=list)
    expenses: list[ExpenseSummaryOut]


class GroupNetOut(BaseModel):
    group_id: str
    group_name: str
    member_name: str | None
    net_paise: int


class PairwiseNetOut(BaseModel):
    user_id: str
    name: str
    net_paise: int


class MyBalancesOut(BaseModel):
    groups: list[GroupNetOut]
    total_owed_to_me_paise: int
    total_i_owe_paise: int
    net_paise: int
    pairwise_suggestions: list[PairwiseNetOut]


class AuditLogOut(BaseModel):
    id: int
    group_id: str
    expense_id: str | None
    target_expense_id: str | None
    action: str
    transcript: str | None
    source: str | None
    old_values: dict[str, Any] | None
    new_values: dict[str, Any] | None
    created_at: datetime
