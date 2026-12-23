"""Deterministic expense resolution, persistence, balances, and UPI links.

No LLM or float arithmetic lives here: parsed names/amounts are validated
against group members, fed to ``backend.splitter``, and persisted atomically
with their idempotency key and audit history.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.models import (
    AuditLog,
    Expense,
    ExpenseItem,
    Group,
    IdempotencyKey,
    Member,
)
from backend.schemas import GroupCreate, ParsedExpense
from backend.splitter import Item as SplitterItem
from backend.splitter import simplify_debts, split_bill


class ExpenseServiceError(Exception):
    """Base error for service-layer failures."""


class GroupNotFoundError(ExpenseServiceError):
    """The requested group does not exist."""


class ExpenseValidationError(ExpenseServiceError):
    """Extracted expense data cannot be resolved into a valid split."""


class IdempotencyConflictError(ExpenseServiceError):
    """An Idempotency-Key was reused with a different request payload."""


@dataclass(frozen=True)
class PreparedItem:
    name: str
    amount_paise: int
    payer: Member
    participant_member_ids: tuple[str, ...]
    excluded_member_ids: tuple[str, ...]
    shares_by_member_id: dict[str, int]


@dataclass(frozen=True)
class PreparedExpense:
    group: Group
    payer: Member
    merchant: str | None
    total_paise: int
    items: tuple[PreparedItem, ...]
    shares_by_member_id: dict[str, int]
    balances_by_member_id: dict[str, int]
    parsed: ParsedExpense


# ---------------------------------------------------------------------------
# Small deterministic helpers
# ---------------------------------------------------------------------------


def normalize_name(name: str) -> str:
    return " ".join(name.split())


def name_key(name: str) -> str:
    return normalize_name(name).casefold()


def _json_dumps(value: Any) -> str:
    return json.dumps(value, separators=(",", ":"), sort_keys=True)


def _iso_utc(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    else:
        value = value.astimezone(timezone.utc)
    return value.isoformat()


def format_paise_as_rupees(amount_paise: int) -> str:
    """Format integer paise as a UPI decimal string without floats."""
    if isinstance(amount_paise, bool) or not isinstance(amount_paise, int) or amount_paise < 0:
        raise ValueError("amount_paise must be a non-negative integer")
    return f"{amount_paise // 100}.{amount_paise % 100:02d}"


def build_upi_link(upi_id: str | None, amount_paise: int) -> str | None:
    """Build a ``upi://pay?pa=...&am=...&cu=INR`` deep link."""
    if not upi_id:
        return None
    rupees = format_paise_as_rupees(amount_paise)
    return f"upi://pay?pa={quote(upi_id, safe='@')}&am={rupees}&cu=INR"


def compute_request_hash(
    group_id: str, *, transcript: str | None = None, audio_sha256: str | None = None
) -> str:
    if audio_sha256 is not None:
        payload: dict[str, Any] = {
            "group_id": group_id,
            "kind": "audio",
            "audio_sha256": audio_sha256,
        }
    else:
        payload = {"group_id": group_id, "kind": "transcript", "transcript": transcript}
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Groups and members
# ---------------------------------------------------------------------------


def create_group(session: Session, payload: GroupCreate) -> Group:
    group = Group(name=payload.name)
    for index, member_payload in enumerate(payload.members):
        name = normalize_name(member_payload.name)
        group.members.append(
            Member(
                name=name,
                name_key=name_key(name),
                upi_id=member_payload.upi_id,
                sort_order=index,
            )
        )
    session.add(group)
    session.commit()
    session.refresh(group)
    return group


def get_group(session: Session, group_id: str) -> Group:
    group = session.get(Group, group_id)
    if group is None:
        raise GroupNotFoundError(f"group {group_id!r} was not found")
    return group


def _members_by_id(group: Group) -> dict[str, Member]:
    return {member.id: member for member in group.members}


def _resolve_member(
    raw_name: str, members_by_key: dict[str, Member], *, field: str
) -> Member:
    member = members_by_key.get(name_key(raw_name))
    if member is None:
        known = ", ".join(sorted(m.name for m in members_by_key.values()))
        raise ExpenseValidationError(
            f"unknown member {raw_name!r} in {field}; group members are: {known}"
        )
    return member


def _dedupe_members(members: Sequence[Member]) -> list[Member]:
    seen: set[str] = set()
    result: list[Member] = []
    for member in members:
        if member.id not in seen:
            seen.add(member.id)
            result.append(member)
    return result


# ---------------------------------------------------------------------------
# Resolve ParsedExpense -> deterministic split
# ---------------------------------------------------------------------------


def prepare_expense(group: Group, parsed: ParsedExpense) -> PreparedExpense:
    """Validate parsed names/amounts and compute splits via backend.splitter."""
    members = list(group.members)
    members_by_key = {member.name_key: member for member in members}
    members_by_id = {member.id: member for member in members}

    participants = _dedupe_members(
        [_resolve_member(name, members_by_key, field="participants") for name in parsed.participants]
    )
    if not participants:
        raise ExpenseValidationError("participants must not be empty")
    participant_ids = {member.id for member in participants}

    payer = _resolve_member(parsed.payer_name, members_by_key, field="payer_name")

    top_exclusions = _dedupe_members(
        [_resolve_member(name, members_by_key, field="exclusions") for name in parsed.exclusions]
    )
    for excluded in top_exclusions:
        if excluded.id not in participant_ids:
            raise ExpenseValidationError(
                f"exclusion {excluded.name!r} is not in participants"
            )

    splitter_items: list[SplitterItem] = []
    item_meta: list[dict[str, Any]] = []

    if parsed.items:
        items_sum = 0
        for index, parsed_item in enumerate(parsed.items):
            name = parsed_item.name
            amount = parsed_item.amount_paise
            if amount < 0:  # pragma: no cover - Pydantic already guards this
                raise ExpenseValidationError(f"item {name!r} has a negative amount")

            excluded = _dedupe_members(
                list(top_exclusions)
                + [
                    _resolve_member(raw, members_by_key, field=f"items[{index}].excluded")
                    for raw in parsed_item.excluded
                ]
            )
            for member in excluded:
                if member.id not in participant_ids:
                    raise ExpenseValidationError(
                        f"item {name!r} excludes {member.name!r}, who is not in participants"
                    )
            excluded_ids = {member.id for member in excluded}

            if parsed_item.participants is not None:
                pool = _dedupe_members(
                    [
                        _resolve_member(raw, members_by_key, field=f"items[{index}].participants")
                        for raw in parsed_item.participants
                    ]
                )
                if not pool:
                    raise ExpenseValidationError(
                        f"item {name!r} participants must not be empty"
                    )
                for member in pool:
                    if member.id not in participant_ids:
                        raise ExpenseValidationError(
                            f"item {name!r} participant {member.name!r} is not in participants"
                        )
            else:
                pool = list(participants)

            override: Member | None = None
            if parsed_item.payer_override is not None:
                override = _resolve_member(
                    parsed_item.payer_override,
                    members_by_key,
                    field=f"items[{index}].payer_override",
                )
            actual_payer = override or payer

            if amount > 0 and all(member.id in excluded_ids for member in pool):
                raise ExpenseValidationError(
                    f"item {name!r} has no eligible participants after exclusions"
                )

            splitter_items.append(
                SplitterItem(
                    name=name,
                    amount_paise=amount,
                    excluded=tuple(member.name for member in excluded),
                    payer_override=override.name if override is not None else None,
                    participants=tuple(member.name for member in pool),
                )
            )
            item_meta.append(
                {
                    "name": name,
                    "amount_paise": amount,
                    "payer": actual_payer,
                    "pool": pool,
                    "excluded": excluded,
                }
            )
            items_sum += amount

        if parsed.total_paise is not None and parsed.total_paise != items_sum:
            raise ExpenseValidationError(
                f"total_paise ({parsed.total_paise}) does not match the sum of "
                f"item amounts ({items_sum})"
            )
        total_paise = parsed.total_paise if parsed.total_paise is not None else items_sum
    else:
        if parsed.total_paise is None:
            raise ExpenseValidationError(
                "total_paise is required when no itemized amounts are provided"
            )
        total_paise = parsed.total_paise
        pool = list(participants)
        excluded = list(top_exclusions)
        excluded_ids = {member.id for member in excluded}
        if total_paise > 0 and all(member.id in excluded_ids for member in pool):
            raise ExpenseValidationError(
                "no eligible participants remain after applying exclusions"
            )
        name = parsed.merchant or "Bill"
        splitter_items.append(
            SplitterItem(
                name=name,
                amount_paise=total_paise,
                excluded=tuple(member.name for member in excluded),
                payer_override=None,
                participants=tuple(member.name for member in pool),
            )
        )
        item_meta.append(
            {
                "name": name,
                "amount_paise": total_paise,
                "payer": payer,
                "pool": pool,
                "excluded": excluded,
            }
        )

    if total_paise <= 0:
        raise ExpenseValidationError("expense total must be greater than zero")

    # Every referenced member joins the splitter universe so payers who did not
    # consume anything still receive credit and the ledger balances to zero.
    universe_ids: set[str] = {member.id for member in participants} | {payer.id}
    for meta in item_meta:
        universe_ids.add(meta["payer"].id)
    for parsed_item in parsed.items:
        if parsed_item.payer_override is not None:
            universe_ids.add(
                _resolve_member(
                    parsed_item.payer_override, members_by_key, field="payer_override"
                ).id
            )
    universe = [member for member in members if member.id in universe_ids]

    try:
        result = split_bill(
            [member.name for member in universe],
            splitter_items,
            default_payer=payer.name,
        )
    except (ValueError, TypeError) as exc:
        raise ExpenseValidationError(str(exc)) from exc

    if len(result.items) != len(item_meta):  # pragma: no cover - defensive
        raise AssertionError("splitter returned an unexpected item count")

    prepared_items: list[PreparedItem] = []
    for meta, allocation in zip(item_meta, result.items):
        shares_by_id: dict[str, int] = {}
        for member_name, share in allocation.shares.items():
            member = members_by_key[name_key(member_name)]
            shares_by_id[member.id] = share
        prepared_items.append(
            PreparedItem(
                name=meta["name"],
                amount_paise=meta["amount_paise"],
                payer=meta["payer"],
                participant_member_ids=tuple(member.id for member in meta["pool"]),
                excluded_member_ids=tuple(member.id for member in meta["excluded"]),
                shares_by_member_id=shares_by_id,
            )
        )

    shares_by_id = {
        members_by_key[name_key(member_name)].id: share
        for member_name, share in result.shares.items()
    }
    balances_by_id = {
        members_by_key[name_key(member_name)].id: balance
        for member_name, balance in result.balances.items()
    }

    if sum(shares_by_id.values()) != total_paise:  # pragma: no cover - invariant
        raise AssertionError("split shares must reconcile to total_paise")
    if sum(balances_by_id.values()) != 0:  # pragma: no cover - invariant
        raise AssertionError("expense balances must sum to zero")

    return PreparedExpense(
        group=group,
        payer=payer,
        merchant=parsed.merchant,
        total_paise=total_paise,
        items=tuple(prepared_items),
        shares_by_member_id=shares_by_id,
        balances_by_member_id=balances_by_id,
        parsed=parsed,
    )


# ---------------------------------------------------------------------------
# Persistence: expenses, items, corrections, audit history
# ---------------------------------------------------------------------------


def _expense_snapshot(expense: Expense, members_by_id: dict[str, Member]) -> dict[str, Any]:
    items: list[dict[str, Any]] = []
    for item in expense.items:
        items.append(
            {
                "name": item.name,
                "amount_paise": item.amount_paise,
                "payer_member_id": item.payer_member_id,
                "participant_member_ids": json.loads(item.participant_member_ids_json),
                "excluded_member_ids": json.loads(item.excluded_member_ids_json),
                "shares": json.loads(item.shares_json),
            }
        )
    payer = members_by_id.get(expense.payer_member_id)
    return {
        "id": expense.id,
        "merchant": expense.merchant,
        "total_paise": expense.total_paise,
        "payer_member_id": expense.payer_member_id,
        "payer_name": payer.name if payer else None,
        "version": expense.version,
        "is_correction": expense.is_correction,
        "corrects_expense_id": expense.corrects_expense_id,
        "is_active": expense.is_active,
        "superseded_by_id": expense.superseded_by_id,
        "shares": json.loads(expense.shares_json),
        "items": items,
    }


def _resolve_correction_target(
    session: Session, group: Group, parsed: ParsedExpense
) -> Expense:
    if parsed.target_expense_id is not None:
        target = session.get(Expense, parsed.target_expense_id)
        if target is None or target.group_id != group.id:
            raise ExpenseValidationError(
                f"target_expense_id {parsed.target_expense_id!r} was not found in this group"
            )
        if not target.is_active:
            raise ExpenseValidationError(
                "target expense has already been superseded by a newer correction"
            )
        return target

    target = session.scalars(
        select(Expense)
        .where(Expense.group_id == group.id, Expense.is_active.is_(True))
        .order_by(Expense.created_at.desc(), Expense.id.desc())
        .limit(1)
    ).first()
    if target is None:
        raise ExpenseValidationError(
            "is_correction=true but there is no active expense to correct"
        )
    return target


def persist_expense(
    session: Session,
    prepared: PreparedExpense,
    *,
    transcript: str,
    source: str,
) -> Expense:
    """Write expense, items, supersession, and audit snapshot in one flush."""
    group = prepared.group
    members_by_id = _members_by_id(group)

    target: Expense | None = None
    old_snapshot: dict[str, Any] | None = None
    if prepared.parsed.is_correction:
        target = _resolve_correction_target(session, group, prepared.parsed)
        old_snapshot = _expense_snapshot(target, members_by_id)
        version = target.version + 1
    else:
        version = 1

    expense = Expense(
        group_id=group.id,
        merchant=prepared.merchant,
        total_paise=prepared.total_paise,
        payer_member_id=prepared.payer.id,
        transcript=transcript,
        source=source,
        is_correction=bool(prepared.parsed.is_correction),
        corrects_expense_id=target.id if target is not None else None,
        version=version,
        is_active=True,
        superseded_by_id=None,
        extraction_json=prepared.parsed.model_dump_json(),
        shares_json=_json_dumps(
            {member_id: amount for member_id, amount in prepared.shares_by_member_id.items()}
        ),
    )
    for position, item in enumerate(prepared.items):
        expense.items.append(
            ExpenseItem(
                position=position,
                name=item.name,
                amount_paise=item.amount_paise,
                payer_member_id=item.payer.id,
                participant_member_ids_json=_json_dumps(list(item.participant_member_ids)),
                excluded_member_ids_json=_json_dumps(list(item.excluded_member_ids)),
                shares_json=_json_dumps(
                    {member_id: amount for member_id, amount in item.shares_by_member_id.items()}
                ),
            )
        )
    session.add(expense)
    session.flush()

    if target is not None:
        old_snapshot = dict(old_snapshot or {})
        old_snapshot["is_active"] = False
        old_snapshot["superseded_by_id"] = expense.id
        target.is_active = False
        target.superseded_by_id = expense.id

    new_snapshot = _expense_snapshot(expense, members_by_id)
    session.add(
        AuditLog(
            group_id=group.id,
            expense_id=expense.id,
            target_expense_id=target.id if target is not None else None,
            action="expense_corrected" if target is not None else "expense_created",
            transcript=transcript,
            source=source,
            old_values_json=_json_dumps(old_snapshot) if old_snapshot is not None else None,
            new_values_json=_json_dumps(new_snapshot),
        )
    )
    session.flush()
    return expense


# ---------------------------------------------------------------------------
# Read models: balances, settlements, UPI deep links, audit
# ---------------------------------------------------------------------------


def group_balances_and_settlements(
    session: Session, group: Group
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    members = list(group.members)
    members_by_id = {member.id: member for member in members}

    active_expenses = session.scalars(
        select(Expense).where(Expense.group_id == group.id, Expense.is_active.is_(True))
    ).all()

    paid: dict[str, int] = {member.id: 0 for member in members}
    owed: dict[str, int] = {member.id: 0 for member in members}
    for expense in active_expenses:
        paid[expense.payer_member_id] += expense.total_paise
        shares = json.loads(expense.shares_json)
        for member_id, amount in shares.items():
            owed[member_id] += amount

    balances = {member.id: paid[member.id] - owed[member.id] for member in members}
    if sum(balances.values()) != 0:  # pragma: no cover - invariant
        raise AssertionError("group balances must sum to zero")

    balance_rows = [
        {
            "member_id": member.id,
            "name": member.name,
            "upi_id": member.upi_id,
            "balance_paise": balances[member.id],
        }
        for member in members
    ]

    settlement_rows: list[dict[str, Any]] = []
    for transfer in simplify_debts(balances):
        debtor = members_by_id[transfer.debtor]
        creditor = members_by_id[transfer.creditor]
        settlement_rows.append(
            {
                "from_member_id": debtor.id,
                "from_name": debtor.name,
                "to_member_id": creditor.id,
                "to_name": creditor.name,
                "to_upi_id": creditor.upi_id,
                "amount_paise": transfer.amount_paise,
                "amount_rupees": format_paise_as_rupees(transfer.amount_paise),
                "upi_link": build_upi_link(creditor.upi_id, transfer.amount_paise),
            }
        )
    settlement_rows.sort(
        key=lambda row: (row["from_name"], row["to_name"], row["amount_paise"])
    )
    return balance_rows, settlement_rows


def _shares_by_name(
    shares_by_member_id: dict[str, int], members: Sequence[Member]
) -> dict[str, int]:
    return {
        member.name: shares_by_member_id[member.id]
        for member in members
        if member.id in shares_by_member_id
    }


def build_voice_expense_response(
    session: Session,
    group: Group,
    prepared: PreparedExpense,
    expense: Expense,
) -> dict[str, Any]:
    members = list(group.members)
    members_by_id = {member.id: member for member in members}

    item_rows = []
    for prepared_item in prepared.items:
        item_rows.append(
            {
                "name": prepared_item.name,
                "amount_paise": prepared_item.amount_paise,
                "payer_id": prepared_item.payer.id,
                "payer_name": prepared_item.payer.name,
                "shares": _shares_by_name(
                    prepared_item.shares_by_member_id, members
                ),
            }
        )

    balances, settlements = group_balances_and_settlements(session, group)
    return {
        "expense": {
            "id": expense.id,
            "group_id": expense.group_id,
            "merchant": expense.merchant,
            "total_paise": expense.total_paise,
            "payer_id": prepared.payer.id,
            "payer_name": prepared.payer.name,
            "version": expense.version,
            "is_correction": expense.is_correction,
            "corrects_expense_id": expense.corrects_expense_id,
            "superseded_expense_id": expense.superseded_by_id,
            "transcript": expense.transcript,
            "items": item_rows,
            "shares": _shares_by_name(prepared.shares_by_member_id, members),
            "balances": _shares_by_name(prepared.balances_by_member_id, members),
            "created_at": _iso_utc(expense.created_at),
        },
        "balances": balances,
        "settlements": settlements,
    }


def build_group_state(session: Session, group: Group) -> dict[str, Any]:
    balances, settlements = group_balances_and_settlements(session, group)
    members_by_id = _members_by_id(group)

    expenses = session.scalars(
        select(Expense)
        .where(Expense.group_id == group.id)
        .order_by(Expense.created_at.asc(), Expense.id.asc())
    ).all()
    expense_rows = [
        {
            "id": expense.id,
            "merchant": expense.merchant,
            "total_paise": expense.total_paise,
            "payer_name": members_by_id[expense.payer_member_id].name,
            "version": expense.version,
            "is_correction": expense.is_correction,
            "corrects_expense_id": expense.corrects_expense_id,
            "superseded_by_id": expense.superseded_by_id,
            "is_active": expense.is_active,
            "created_at": _iso_utc(expense.created_at),
        }
        for expense in expenses
    ]

    return {
        "id": group.id,
        "name": group.name,
        "members": [
            {"id": member.id, "name": member.name, "upi_id": member.upi_id}
            for member in group.members
        ],
        "balances": balances,
        "settlements": settlements,
        "expenses": expense_rows,
    }


def build_group_audit(session: Session, group: Group) -> list[dict[str, Any]]:
    logs = session.scalars(
        select(AuditLog)
        .where(AuditLog.group_id == group.id)
        .order_by(AuditLog.id.asc())
    ).all()
    return [
        {
            "id": log.id,
            "group_id": log.group_id,
            "expense_id": log.expense_id,
            "target_expense_id": log.target_expense_id,
            "action": log.action,
            "transcript": log.transcript,
            "source": log.source,
            "old_values": json.loads(log.old_values_json) if log.old_values_json else None,
            "new_values": json.loads(log.new_values_json) if log.new_values_json else None,
            "created_at": _iso_utc(log.created_at),
        }
        for log in logs
    ]


# ---------------------------------------------------------------------------
# Idempotency
# ---------------------------------------------------------------------------


def find_idempotency_replay(
    session: Session, *, key: str, request_hash: str
) -> tuple[dict[str, Any], int] | None:
    existing = session.scalar(select(IdempotencyKey).where(IdempotencyKey.key == key))
    if existing is None:
        return None
    if existing.request_hash != request_hash:
        raise IdempotencyConflictError(
            "Idempotency-Key was already used with a different request"
        )
    return json.loads(existing.response_json), existing.status_code


def commit_with_idempotency(
    session: Session,
    *,
    key: str,
    group_id: str,
    request_hash: str,
    response: dict[str, Any],
    expense_id: str,
    status_code: int = 201,
) -> tuple[dict[str, Any], bool]:
    """Atomically persist the transaction and its idempotency record.

    Returns ``(response_body, replayed)``. If a concurrent retry won the race
    on the unique key, the transaction is rolled back and the stored response
    is returned instead.
    """
    session.add(
        IdempotencyKey(
            key=key,
            group_id=group_id,
            request_hash=request_hash,
            status_code=status_code,
            response_json=_json_dumps(response),
            expense_id=expense_id,
        )
    )
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        replay = find_idempotency_replay(session, key=key, request_hash=request_hash)
        if replay is None:  # pragma: no cover - defensive
            raise
        return replay[0], True
    return response, False
