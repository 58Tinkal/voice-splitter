"""Deterministic expense resolution, persistence, balances, and UPI links.

No LLM or float arithmetic lives here: parsed names/amounts are validated
against group members, fed to ``backend.splitter``, and persisted atomically
with their idempotency key and audit history.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from difflib import get_close_matches
from typing import Any
from urllib.parse import quote

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.auth import mask_email, user_display_name
from backend.categories import normalize_category
from backend.models import (
    AuditLog,
    Expense,
    ExpenseItem,
    ExpensePayer,
    Group,
    GroupMembership,
    IdempotencyKey,
    Member,
    SettlementPayment,
    User,
)
from backend.schemas import GroupCreate, ParsedExpense, ParsedItem
from backend.splitter import Item as SplitterItem
from backend.splitter import prorate_paise, simplify_debts, split_bill


class ExpenseServiceError(Exception):
    """Base error for service-layer failures."""


class GroupNotFoundError(ExpenseServiceError):
    """The requested group does not exist."""


class GroupForbiddenError(ExpenseServiceError):
    """The logged-in user is not the group owner or a joined member."""


class ExpenseValidationError(ExpenseServiceError):
    """Extracted expense data cannot be resolved into a valid split."""


class IdempotencyConflictError(ExpenseServiceError):
    """An Idempotency-Key was reused with a different request payload."""


class ExpenseNotFoundError(ExpenseServiceError):
    """The requested expense does not exist in the group."""


class ExpenseForbiddenError(ExpenseServiceError):
    """The logged-in user is not allowed to change this expense."""


class ExpenseConflictError(ExpenseServiceError):
    """The expense changed or cannot accept the requested edit/delete."""


class PaymentValidationError(ExpenseServiceError):
    """A settlement payment references invalid members or fields."""


class PaymentConflictError(ExpenseServiceError):
    """A settlement payment does not match current outstanding balances."""


class PaymentForbiddenError(ExpenseServiceError):
    """The logged-in user cannot undo this settlement payment."""


class PaymentNotFoundError(ExpenseServiceError):
    """The requested settlement payment does not exist in the group."""


class MemberNotFoundError(ExpenseServiceError):
    """The requested member does not exist in the group."""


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
    payer_contributions: tuple[tuple[Member, int], ...] = ()
    category: str = "Other"


# ---------------------------------------------------------------------------
# Small deterministic helpers
# ---------------------------------------------------------------------------


def normalize_name(name: str) -> str:
    return " ".join(name.split())


def name_key(name: str) -> str:
    return normalize_name(name).casefold()


def build_whisper_prompt(
    member_names: Sequence[str],
    aliases: Mapping[str, Sequence[str]] | None = None,
) -> str:
    """Short Hinglish/bill context that biases Whisper toward correct names.

    Whisper treats this as the preceding text, so exact member names, spoken
    nicknames, and domain words are spelled consistently instead of guessed.
    """
    unique_names = list(
        dict.fromkeys(name for name in (normalize_name(n) for n in member_names) if name)
    )
    described: list[str] = []
    for name in unique_names:
        nicknames = [
            normalize_name(alias)
            for alias in (aliases or {}).get(name, ())
            if normalize_name(alias)
        ]
        described.append(
            f"{name} (also called {', '.join(nicknames)})" if nicknames else name
        )

    prompt = (
        "Voice Splitter: a Hinglish bill. The speaker says who paid, item names "
        "and rupee amounts."
    )
    if described:
        prompt += f" Group members: {'; '.join(described)}."
    return prompt + " Words: rupees, kitna, share karenge, exclude karo, kharcha."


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
    group_id: str,
    *,
    transcript: str | None = None,
    audio_sha256: str | None = None,
    user_id: str | None = None,
) -> str:
    if audio_sha256 is not None:
        payload: dict[str, Any] = {
            "group_id": group_id,
            "kind": "audio",
            "audio_sha256": audio_sha256,
        }
    else:
        payload = {"group_id": group_id, "kind": "transcript", "transcript": transcript}
    if user_id is not None:
        payload["user_id"] = user_id
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Groups and members
# ---------------------------------------------------------------------------


def create_group(
    session: Session, payload: GroupCreate, *, owner_user_id: str | None = None
) -> Group:
    requested_user_ids = {
        member.user_id for member in payload.members if member.user_id
    }
    users_by_id: dict[str, User] = {}
    if requested_user_ids:
        users_by_id = {
            user.id: user
            for user in session.scalars(
                select(User).where(User.id.in_(requested_user_ids))
            ).all()
        }
        if len(users_by_id) != len(requested_user_ids):
            raise ExpenseValidationError(
                "one or more selected users no longer exist"
            )

    group = Group(name=payload.name, owner_user_id=owner_user_id)
    linked_member_user_ids: set[str] = set()
    seen_user_ids: set[str] = set()
    seen_member_keys: set[str] = set()
    for index, member_payload in enumerate(payload.members):
        linked_user = (
            users_by_id.get(member_payload.user_id)
            if member_payload.user_id
            else None
        )
        if linked_user is not None:
            if linked_user.id in seen_user_ids:
                raise ExpenseValidationError(
                    "each registered user can only be added once"
                )
            seen_user_ids.add(linked_user.id)
        name = normalize_name(
            user_display_name(linked_user)
            if linked_user is not None
            else member_payload.name
        )
        member_key = name_key(name)
        if member_key in seen_member_keys:
            raise ExpenseValidationError(f"duplicate member name: {name!r}")
        seen_member_keys.add(member_key)
        group.members.append(
            Member(
                name=name,
                name_key=member_key,
                user_id=linked_user.id if linked_user is not None else None,
                upi_id=member_payload.upi_id,
                sort_order=index,
            )
        )
        if linked_user is not None and linked_user.id != owner_user_id:
            linked_member_user_ids.add(linked_user.id)

    session.add(group)
    try:
        session.flush()
        for linked_user_id in sorted(linked_member_user_ids):
            session.add(
                GroupMembership(group_id=group.id, user_id=linked_user_id)
            )
        session.commit()
    except IntegrityError:
        session.rollback()
        raise
    session.refresh(group)
    return group


def _escape_like(value: str) -> str:
    return (
        value.replace("\\", "\\\\")
        .replace("%", "\\%")
        .replace("_", "\\_")
    )


def search_member_suggestions(
    session: Session, *, user_id: str, query: str, limit: int = 10
) -> list[dict[str, Any]]:
    """Suggest registered users and existing contacts for new group members."""
    cleaned = query.strip()
    if not cleaned:
        return []
    pattern = f"%{_escape_like(cleaned)}%"
    results: list[dict[str, Any]] = []
    seen_keys: set[str] = set()
    users_by_name_key: dict[str, dict[str, Any]] = {}

    users = session.scalars(
        select(User)
        .where(func.coalesce(User.name, User.email).ilike(pattern, escape="\\"))
        .order_by(func.lower(func.coalesce(User.name, User.email)).asc(), User.id.asc())
        .limit(limit)
    ).all()
    for user in users:
        display_name = user_display_name(user)
        entry = {
            "key": f"user:{user.id}",
            "kind": "user",
            "user_id": user.id,
            "name": display_name,
            "email_hint": mask_email(user.email),
            "upi_id": None,
        }
        results.append(entry)
        seen_keys.add(entry["key"])
        users_by_name_key[name_key(display_name)] = entry

    accessible_group_ids = select(Group.id).where(
        or_(
            Group.owner_user_id == user_id,
            Group.id.in_(
                select(GroupMembership.group_id).where(
                    GroupMembership.user_id == user_id
                )
            ),
        )
    )
    contact_rows = session.execute(
        select(Member.name, Member.upi_id)
        .where(
            Member.group_id.in_(accessible_group_ids),
            Member.user_id.is_(None),
            Member.name.ilike(pattern, escape="\\"),
        )
        .order_by(func.lower(Member.name).asc(), Member.name.asc())
        .limit(limit * 2)
    ).all()
    for raw_name, raw_upi in contact_rows:
        contact_name = normalize_name(raw_name)
        key = name_key(contact_name)
        if key in users_by_name_key:
            existing = users_by_name_key[key]
            if existing["upi_id"] is None and raw_upi:
                existing["upi_id"] = raw_upi
            continue
        contact_key = f"contact:{key}"
        if contact_key in seen_keys:
            continue
        if len(results) >= limit:
            break
        results.append(
            {
                "key": contact_key,
                "kind": "contact",
                "user_id": None,
                "name": contact_name,
                "email_hint": None,
                "upi_id": raw_upi,
            }
        )
        seen_keys.add(contact_key)

    return results[:limit]


def get_group(session: Session, group_id: str) -> Group:
    group = session.get(Group, group_id)
    if group is None:
        raise GroupNotFoundError(f"group {group_id!r} was not found")
    return group


def list_groups(session: Session, user_id: str) -> list[Group]:
    """List groups owned by or joined by a user."""
    joined_group_ids = select(GroupMembership.group_id).where(
        GroupMembership.user_id == user_id
    )
    return list(
        session.scalars(
            select(Group)
            .where(
                or_(
                    Group.owner_user_id == user_id,
                    Group.id.in_(joined_group_ids),
                )
            )
            .order_by(Group.created_at.desc(), Group.id.desc())
        ).all()
    )


def assert_group_access(session: Session, group: Group, *, user_id: str) -> None:
    """Require the user to be the group owner or a joined member."""
    if group.owner_user_id == user_id:
        return
    membership_id = session.scalar(
        select(GroupMembership.id).where(
            GroupMembership.group_id == group.id,
            GroupMembership.user_id == user_id,
        )
    )
    if membership_id is None:
        raise GroupForbiddenError("you do not have access to this group")


def join_group(session: Session, group_id: str, *, user_id: str) -> Group:
    """Join a group via its private link; repeated joins are idempotent."""
    group = session.get(Group, group_id)
    if group is None:
        raise GroupNotFoundError(f"group {group_id!r} was not found")
    if group.owner_user_id == user_id:
        return group

    existing = session.scalar(
        select(GroupMembership).where(
            GroupMembership.group_id == group.id,
            GroupMembership.user_id == user_id,
        )
    )
    if existing is not None:
        return group

    session.add(GroupMembership(group_id=group.id, user_id=user_id))
    try:
        session.commit()
    except IntegrityError:
        # Another request joined the same group concurrently; joining is idempotent.
        session.rollback()
        group = session.get(Group, group_id)
        if group is None:
            raise GroupNotFoundError(f"group {group_id!r} was not found")
    return group


def build_user_net_summary(session: Session, user: User) -> dict[str, Any]:
    """The user's net position across every group they belong to.

    ``net_paise`` per group is the sum of the balances of members linked to
    this user (positive = the user is owed money). Pairwise suggestions net the
    same registered person's balances across shared groups, from this user's
    perspective: positive means they owe the user, negative means the user owes
    them.
    """
    groups = list_groups(session, user.id)
    group_rows: list[dict[str, Any]] = []
    pairwise: dict[str, int] = {}
    member_names: dict[str, str] = {}

    for group in groups:
        members = list(group.members)
        mine = [member for member in members if member.user_id == user.id]
        my_ids = {member.id for member in mine}
        balance_rows, _settlements = group_balances_and_settlements(session, group)
        balances_by_id = {
            row["member_id"]: row["balance_paise"] for row in balance_rows
        }
        group_rows.append(
            {
                "group_id": group.id,
                "group_name": group.name,
                "member_name": mine[0].name if mine else None,
                "net_paise": sum(balances_by_id.get(member_id, 0) for member_id in my_ids),
            }
        )
        for member in members:
            if member.user_id is None or member.user_id == user.id:
                continue
            # Positive = that person is owed, so the user owes them.
            pairwise[member.user_id] = pairwise.get(member.user_id, 0) - balances_by_id.get(
                member.id, 0
            )
            member_names[member.user_id] = member.name

    users_by_id: dict[str, User] = {}
    if pairwise:
        users_by_id = {
            found.id: found
            for found in session.scalars(
                select(User).where(User.id.in_(pairwise))
            ).all()
        }

    pairwise_rows = sorted(
        (
            {
                "user_id": other_id,
                "name": (
                    user_display_name(users_by_id[other_id])
                    if other_id in users_by_id
                    else member_names[other_id]
                ),
                "net_paise": amount,
            }
            for other_id, amount in pairwise.items()
            if amount != 0
        ),
        key=lambda row: (-abs(row["net_paise"]), row["user_id"]),
    )

    group_nets = [row["net_paise"] for row in group_rows]
    return {
        "groups": group_rows,
        "total_owed_to_me_paise": sum(amount for amount in group_nets if amount > 0),
        "total_i_owe_paise": -sum(amount for amount in group_nets if amount < 0),
        "net_paise": sum(group_nets),
        "pairwise_suggestions": pairwise_rows,
    }


def update_member_upi(
    session: Session,
    group: Group,
    member_id: str,
    *,
    upi_id: str | None,
    user_id: str,
) -> Member:
    """Add, change, or clear a member's UPI ID.

    Any member with access to the group may do this so settlement UPI links stay
    correct. The change is audited and an unchanged UPI ID is a no-op.
    """
    member = session.get(Member, member_id)
    if member is None or member.group_id != group.id:
        raise MemberNotFoundError(f"member {member_id!r} was not found in this group")

    old_upi_id = member.upi_id
    if old_upi_id == upi_id:
        return member

    member.upi_id = upi_id
    session.add(
        AuditLog(
            group_id=group.id,
            action="member_upi_updated",
            old_values_json=_json_dumps(
                {"member_id": member.id, "member_name": member.name, "upi_id": old_upi_id}
            ),
            new_values_json=_json_dumps(
                {
                    "member_id": member.id,
                    "member_name": member.name,
                    "upi_id": upi_id,
                    "updated_by_user_id": user_id,
                }
            ),
        )
    )
    session.commit()
    return member


def _assert_alias_available(group: Group, alias: str) -> None:
    key = name_key(alias)
    for other in group.members:
        used = {other.name_key} | {name_key(item) for item in member_aliases(other)}
        if key in used:
            raise ExpenseValidationError(f"{alias!r} is already used by {other.name}")


def add_member_alias(
    session: Session,
    group: Group,
    member_id: str,
    *,
    alias: str,
    user_id: str,
) -> Member:
    """Add a spoken nickname that voice extraction resolves to this member."""
    member = session.get(Member, member_id)
    if member is None or member.group_id != group.id:
        raise MemberNotFoundError(f"member {member_id!r} was not found in this group")
    cleaned = " ".join(alias.split())
    if not cleaned:
        raise ExpenseValidationError("alias must not be empty")

    existing = member_aliases(member)
    if any(name_key(item) == name_key(cleaned) for item in existing):
        return member

    _assert_alias_available(group, cleaned)
    _save_member_aliases(member, [*existing, cleaned])
    session.add(
        AuditLog(
            group_id=group.id,
            action="member_alias_added",
            new_values_json=_json_dumps(
                {
                    "member_id": member.id,
                    "member_name": member.name,
                    "alias": cleaned,
                    "updated_by_user_id": user_id,
                }
            ),
        )
    )
    session.commit()
    return member


def remove_member_alias(
    session: Session,
    group: Group,
    member_id: str,
    *,
    alias: str,
    user_id: str,
) -> Member:
    """Remove a spoken nickname from a member."""
    member = session.get(Member, member_id)
    if member is None or member.group_id != group.id:
        raise MemberNotFoundError(f"member {member_id!r} was not found in this group")

    existing = member_aliases(member)
    key = name_key(alias)
    remaining = [item for item in existing if name_key(item) != key]
    if len(remaining) == len(existing):
        raise ExpenseValidationError(f"alias {alias!r} was not found on {member.name}")

    _save_member_aliases(member, remaining)
    session.add(
        AuditLog(
            group_id=group.id,
            action="member_alias_removed",
            old_values_json=_json_dumps(
                {
                    "member_id": member.id,
                    "member_name": member.name,
                    "alias": next(item for item in existing if name_key(item) == key),
                    "updated_by_user_id": user_id,
                }
            ),
        )
    )
    session.commit()
    return member


def _members_by_id(group: Group) -> dict[str, Member]:
    return {member.id: member for member in group.members}


def member_aliases(member: Member) -> list[str]:
    """Spoken nicknames stored as a JSON list; corrupt values read as empty."""
    try:
        raw = json.loads(member.aliases_json or "[]")
    except ValueError:
        return []
    if not isinstance(raw, list):
        return []
    return [alias for alias in raw if isinstance(alias, str) and alias.strip()]


def member_name_variants(group: Group) -> list[str]:
    """Canonical member names plus spoken aliases, deduplicated, for extraction."""
    variants: list[str] = []
    seen: set[str] = set()
    for member in group.members:
        for candidate in (member.name, *member_aliases(member)):
            key = name_key(candidate)
            if key not in seen:
                seen.add(key)
                variants.append(candidate)
    return variants


def _member_lookup(members: Sequence[Member]) -> dict[str, Member]:
    """Name/alias key -> member. Real names win over aliases on collision."""
    lookup: dict[str, Member] = {}
    for member in members:
        lookup.setdefault(member.name_key, member)
    for member in members:
        for alias in member_aliases(member):
            lookup.setdefault(name_key(alias), member)
    return lookup


def _save_member_aliases(member: Member, aliases: Sequence[str]) -> None:
    member.aliases_json = _json_dumps(list(aliases))


def _resolve_member(
    raw_name: str, members_by_key: dict[str, Member], *, field: str
) -> Member:
    member = members_by_key.get(name_key(raw_name))
    if member is None:
        known_members = sorted(
            {seen.id: seen for seen in members_by_key.values()}.values(),
            key=lambda m: m.name,
        )
        known = ", ".join(m.name for m in known_members)
        suggestions = get_close_matches(
            normalize_name(raw_name), [m.name for m in known_members], n=3, cutoff=0.6
        )
        hint = (
            f" Did you mean: {', '.join(suggestions)}?" if suggestions else ""
        )
        raise ExpenseValidationError(
            f"unknown member {raw_name!r} in {field}; group members are: {known}.{hint}"
        )
    return member


def _resolve_share_map(
    raw: dict[str, int] | None,
    members_by_key: dict[str, Member],
    *,
    field: str,
) -> dict[str, int] | None:
    if raw is None:
        return None
    resolved: dict[str, int] = {}
    for raw_name, value in raw.items():
        member = _resolve_member(raw_name, members_by_key, field=field)
        if member.name in resolved:
            raise ExpenseValidationError(f"{field} lists {member.name!r} twice")
        resolved[member.name] = value
    return resolved


def _dedupe_members(members: Sequence[Member]) -> list[Member]:
    seen: set[str] = set()
    result: list[Member] = []
    for member in members:
        if member.id not in seen:
            seen.add(member.id)
            result.append(member)
    return result


def build_clarifications(
    group: Group, parsed: ParsedExpense
) -> list[dict[str, Any]]:
    """Ready-made resolutions for the common validation failures.

    Every option carries a complete corrected ``ParsedExpense`` computed here,
    so the client only displays labels and never calculates money amounts.
    """
    members = list(group.members)
    members_by_key = {member.name_key: member for member in members}
    member_names = [member.name for member in members]

    clarifications: list[dict[str, Any]] = []

    items_sum = sum(item.amount_paise for item in parsed.items)
    if parsed.items and parsed.total_paise is not None and parsed.total_paise != items_sum:
        options: list[dict[str, Any]] = []
        if parsed.total_paise > items_sum:
            remaining = parsed.total_paise - items_sum
            options.append(
                {
                    "id": "add_remaining_item",
                    "label": (
                        f"Keep ₹{format_paise_as_rupees(parsed.total_paise)} total and add a "
                        f"₹{format_paise_as_rupees(remaining)} remaining item"
                    ),
                    "patch": parsed.model_copy(
                        update={
                            "items": [
                                *parsed.items,
                                ParsedItem(name="remaining", amount_paise=remaining),
                            ]
                        }
                    ),
                }
            )
        options.append(
            {
                "id": "use_items_total",
                "label": f"Use the items' total of ₹{format_paise_as_rupees(items_sum)}",
                "patch": parsed.model_copy(update={"total_paise": None}),
            }
        )
        clarifications.append(
            {
                "code": "total_mismatch",
                "question": (
                    f"You said the total is ₹{format_paise_as_rupees(parsed.total_paise)} "
                    f"but the items add up to ₹{format_paise_as_rupees(items_sum)}. "
                    "Which is correct?"
                ),
                "options": options,
            }
        )

    participant_keys = {name_key(name) for name in parsed.participants}
    for index, item in enumerate(parsed.items):
        missing = [
            name for name in item.excluded if name_key(name) not in participant_keys
        ]
        if not missing:
            continue
        missing_keys = {name_key(name) for name in missing}
        names = ", ".join(missing)
        clarifications.append(
            {
                "code": f"item_exclusion_not_participant:{index}",
                "question": (
                    f"{names} is excluded from {item.name} but isn't sharing the bill. "
                    "Should they share the rest of the bill?"
                ),
                "options": [
                    {
                        "id": "include_member",
                        "label": f"Yes, include {names} in the bill",
                        "patch": parsed.model_copy(
                            update={
                                "participants": [*parsed.participants, *missing]
                            }
                        ),
                    },
                    {
                        "id": "drop_exclusion",
                        "label": f"No, remove the {item.name} exclusion",
                        "patch": parsed.model_copy(
                            update={
                                "items": [
                                    other.model_copy(
                                        update={
                                            "excluded": [
                                                name
                                                for name in other.excluded
                                                if name_key(name) not in missing_keys
                                            ]
                                        }
                                    )
                                    if position == index
                                    else other
                                    for position, other in enumerate(parsed.items)
                                ]
                            }
                        ),
                    },
                ],
            }
        )
        break

    bill_missing = [
        name for name in parsed.exclusions if name_key(name) not in participant_keys
    ]
    if bill_missing:
        bill_keys = {name_key(name) for name in bill_missing}
        names = ", ".join(bill_missing)
        clarifications.append(
            {
                "code": "bill_exclusion_not_participant",
                "question": (
                    f"{names} is excluded from the whole bill but isn't sharing it. "
                    "Should they share the bill?"
                ),
                "options": [
                    {
                        "id": "include_member",
                        "label": f"Yes, include {names} in the bill",
                        "patch": parsed.model_copy(
                            update={
                                "participants": [*parsed.participants, *bill_missing]
                            }
                        ),
                    },
                    {
                        "id": "drop_exclusion",
                        "label": "No, remove the bill exclusion",
                        "patch": parsed.model_copy(
                            update={
                                "exclusions": [
                                    name
                                    for name in parsed.exclusions
                                    if name_key(name) not in bill_keys
                                ]
                            }
                        ),
                    },
                ],
            }
        )

    def replacement(name: str) -> str | None:
        if name_key(name) in members_by_key:
            return None
        matches = get_close_matches(
            normalize_name(name), member_names, n=1, cutoff=0.6
        )
        return matches[0] if matches else None

    payer_match = replacement(parsed.payer_name)
    if payer_match:
        clarifications.append(
            {
                "code": "unknown_payer",
                "question": (
                    f"I couldn't find {parsed.payer_name!r}. Did you mean {payer_match}?"
                ),
                "options": [
                    {
                        "id": "replace_payer",
                        "label": f"Use {payer_match} as the payer",
                        "patch": parsed.model_copy(
                            update={"payer_name": payer_match}
                        ),
                    }
                ],
            }
        )

    participant_replacements = {
        name: replacement(name)
        for name in parsed.participants
        if replacement(name) is not None
    }
    if participant_replacements:
        unknown = ", ".join(participant_replacements)
        suggested = ", ".join(
            match for match in participant_replacements.values() if match
        )
        clarifications.append(
            {
                "code": "unknown_participant",
                "question": f"I couldn't find {unknown}. Did you mean {suggested}?",
                "options": [
                    {
                        "id": "replace_participants",
                        "label": f"Use {suggested}",
                        "patch": parsed.model_copy(
                            update={
                                "participants": [
                                    participant_replacements.get(name) or name
                                    for name in parsed.participants
                                ]
                            }
                        ),
                    }
                ],
            }
        )

    return clarifications


# ---------------------------------------------------------------------------
# Resolve ParsedExpense -> deterministic split
# ---------------------------------------------------------------------------


def prepare_expense(group: Group, parsed: ParsedExpense) -> PreparedExpense:
    """Validate parsed names/amounts and compute splits via backend.splitter."""
    members = list(group.members)
    members_by_key = _member_lookup(members)
    members_by_id = {member.id: member for member in members}
    net_adjustment = parsed.tax_paise + parsed.fee_paise - parsed.discount_paise

    try:
        category = normalize_category(parsed.category)
    except ValueError as exc:
        raise ExpenseValidationError(str(exc)) from exc

    participants = _dedupe_members(
        [_resolve_member(name, members_by_key, field="participants") for name in parsed.participants]
    )
    if not participants:
        raise ExpenseValidationError("participants must not be empty")
    participant_ids = {member.id for member in participants}

    payer = _resolve_member(parsed.payer_name, members_by_key, field="payer_name")

    payer_contributions: list[tuple[Member, int]] = []
    if parsed.payers is not None:
        if not parsed.payers:
            raise ExpenseValidationError("payers must not be empty when provided")
        seen_payers: set[str] = set()
        for index, contribution in enumerate(parsed.payers):
            contributor = _resolve_member(
                contribution.name, members_by_key, field=f"payers[{index}].name"
            )
            if contributor.id in seen_payers:
                raise ExpenseValidationError(f"payers lists {contributor.name!r} twice")
            seen_payers.add(contributor.id)
            payer_contributions.append((contributor, contribution.amount_paise))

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
                    exact_shares=_resolve_share_map(
                        parsed_item.exact_shares,
                        members_by_key,
                        field=f"items[{index}].exact_shares",
                    ),
                    weights=_resolve_share_map(
                        parsed_item.weights,
                        members_by_key,
                        field=f"items[{index}].weights",
                    ),
                    percentages=_resolve_share_map(
                        parsed_item.percentages,
                        members_by_key,
                        field=f"items[{index}].percentages",
                    ),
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

        if parsed.discount_paise > items_sum:
            raise ExpenseValidationError(
                f"discount_paise ({parsed.discount_paise}) cannot exceed the "
                f"item amounts ({items_sum})"
            )
        expected_total = items_sum + net_adjustment
        if parsed.total_paise is not None and parsed.total_paise != expected_total:
            raise ExpenseValidationError(
                f"total_paise ({parsed.total_paise}) does not match the sum of "
                f"item amounts ({items_sum}) plus adjustments ({net_adjustment})"
            )
        total_paise = parsed.total_paise if parsed.total_paise is not None else expected_total
    else:
        if parsed.total_paise is None:
            raise ExpenseValidationError(
                "total_paise is required when no itemized amounts are provided"
            )
        if net_adjustment != 0:
            raise ExpenseValidationError(
                "tax, fee, and discount require itemized amounts"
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

    if parsed.payers is not None:
        contributions_total = sum(amount for _, amount in payer_contributions)
        if contributions_total != total_paise:
            raise ExpenseValidationError(
                f"payers sum to {contributions_total}, expected the expense "
                f"total {total_paise}"
            )
        if payer.id not in {member.id for member, _ in payer_contributions}:
            raise ExpenseValidationError(
                f"payer_name {payer.name!r} must also appear in payers"
            )
    else:
        payer_contributions = [(payer, total_paise)]

    # Every referenced member joins the splitter universe so payers who did not
    # consume anything still receive credit and the ledger balances to zero.
    universe_ids: set[str] = {member.id for member in participants} | {payer.id}
    universe_ids.update(member.id for member, _ in payer_contributions)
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
    if net_adjustment:
        adjustment_by_name = prorate_paise(
            result.shares, net_adjustment, rotation=len(splitter_items)
        )
        for member_name, adjustment in adjustment_by_name.items():
            member_id = members_by_key[name_key(member_name)].id
            shares_by_id[member_id] += adjustment
            balances_by_id[member_id] -= adjustment
        # The payers also paid the net adjustment (tax/fee) or received the
        # discount, so the other side is distributed by contribution.
        payer_weights = {member.name: amount for member, amount in payer_contributions}
        for member_name, adjustment in prorate_paise(
            payer_weights, net_adjustment, rotation=len(splitter_items)
        ).items():
            balances_by_id[members_by_key[name_key(member_name)].id] += adjustment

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
        payer_contributions=tuple(payer_contributions),
        category=category,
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
        "tax_paise": expense.tax_paise,
        "fee_paise": expense.fee_paise,
        "discount_paise": expense.discount_paise,
        "category": expense.category,
        "payer_member_id": expense.payer_member_id,
        "payer_name": payer.name if payer else None,
        "version": expense.version,
        "is_correction": expense.is_correction,
        "corrects_expense_id": expense.corrects_expense_id,
        "is_active": expense.is_active,
        "superseded_by_id": expense.superseded_by_id,
        "created_by_user_id": expense.created_by_user_id,
        "deleted_at": _iso_utc(expense.deleted_at) if expense.deleted_at else None,
        "shares": json.loads(expense.shares_json),
        "payers": [
            {"member_id": row.member_id, "amount_paise": row.amount_paise}
            for row in expense.payers
        ],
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
        if not target.is_active or target.deleted_at is not None:
            raise ExpenseValidationError(
                "target expense has already been superseded by a newer correction"
            )
        return target

    target = session.scalars(
        select(Expense)
        .where(
            Expense.group_id == group.id,
            Expense.is_active.is_(True),
            Expense.deleted_at.is_(None),
        )
        .order_by(Expense.created_at.desc(), Expense.id.desc())
        .limit(1)
    ).first()
    if target is None:
        raise ExpenseValidationError(
            "is_correction=true but there is no active expense to correct"
        )
    return target


def _assert_can_modify(expense: Expense, user_id: str | None) -> None:
    if user_id is None or expense.created_by_user_id != user_id:
        raise ExpenseForbiddenError("only the user who created this expense can change it")


def get_expense_for_update(
    session: Session,
    group: Group,
    expense_id: str,
    *,
    user_id: str | None,
    expected_version: int | None = None,
    lock: bool = False,
) -> Expense:
    if lock:
        expense = session.scalars(
            select(Expense).where(Expense.id == expense_id).with_for_update()
        ).first()
    else:
        expense = session.get(Expense, expense_id)
    if expense is None or expense.group_id != group.id:
        raise ExpenseNotFoundError(f"expense {expense_id!r} was not found in this group")
    _assert_can_modify(expense, user_id)
    if expense.deleted_at is not None:
        raise ExpenseConflictError("deleted expenses cannot be edited")
    if not expense.is_active:
        raise ExpenseConflictError("only the active version of an expense can be edited")
    if expected_version is not None and expense.version != expected_version:
        raise ExpenseConflictError(
            "expense changed since it was loaded; refresh and try again"
        )
    return expense


def prepare_expense_update(
    group: Group, expense: Expense, parsed: ParsedExpense
) -> PreparedExpense:
    """Treat extracted content as a full replacement of the target expense."""
    replacement = parsed.model_copy(
        update={"is_correction": True, "target_expense_id": expense.id}
    )
    return prepare_expense(group, replacement)


def persist_expense(
    session: Session,
    prepared: PreparedExpense,
    *,
    transcript: str,
    source: str,
    created_by_user_id: str | None = None,
    audit_action: str | None = None,
) -> Expense:
    """Write expense, items, supersession, and audit snapshot in one flush."""
    group = prepared.group
    members_by_id = _members_by_id(group)

    target: Expense | None = None
    old_snapshot: dict[str, Any] | None = None
    if prepared.parsed.is_correction:
        target = _resolve_correction_target(session, group, prepared.parsed)
        _assert_can_modify(target, created_by_user_id)
        old_snapshot = _expense_snapshot(target, members_by_id)
        version = target.version + 1
    else:
        version = 1

    expense = Expense(
        group_id=group.id,
        merchant=prepared.merchant,
        total_paise=prepared.total_paise,
        tax_paise=prepared.parsed.tax_paise,
        fee_paise=prepared.parsed.fee_paise,
        discount_paise=prepared.parsed.discount_paise,
        category=prepared.category,
        payer_member_id=prepared.payer.id,
        transcript=transcript,
        source=source,
        is_correction=bool(prepared.parsed.is_correction),
        corrects_expense_id=target.id if target is not None else None,
        version=version,
        is_active=True,
        superseded_by_id=None,
        created_by_user_id=created_by_user_id,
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
    for member, amount in prepared.payer_contributions:
        expense.payers.append(ExpensePayer(member_id=member.id, amount_paise=amount))
    session.add(expense)
    session.flush()

    if target is not None:
        old_snapshot = dict(old_snapshot or {})
        old_snapshot["is_active"] = False
        old_snapshot["superseded_by_id"] = expense.id
        target.is_active = False
        target.superseded_by_id = expense.id

    new_snapshot = _expense_snapshot(expense, members_by_id)
    if audit_action is None:
        audit_action = "expense_corrected" if target is not None else "expense_created"
    session.add(
        AuditLog(
            group_id=group.id,
            expense_id=expense.id,
            target_expense_id=target.id if target is not None else None,
            action=audit_action,
            transcript=transcript,
            source=source,
            old_values_json=_json_dumps(old_snapshot) if old_snapshot is not None else None,
            new_values_json=_json_dumps(new_snapshot),
        )
    )
    session.flush()
    return expense


def delete_expense(
    session: Session,
    group: Group,
    expense_id: str,
    *,
    user_id: str | None,
) -> Expense:
    """Soft-delete an active expense, preserving audit history and references."""
    expense = session.get(Expense, expense_id)
    if expense is None or expense.group_id != group.id:
        raise ExpenseNotFoundError(f"expense {expense_id!r} was not found in this group")
    _assert_can_modify(expense, user_id)
    if expense.deleted_at is not None:
        raise ExpenseConflictError("expense is already deleted")
    if not expense.is_active:
        raise ExpenseConflictError("only the active version of an expense can be deleted")

    members_by_id = _members_by_id(group)
    expense.is_active = False
    expense.deleted_at = datetime.now(timezone.utc)
    old_snapshot = _expense_snapshot(expense, members_by_id)
    session.add(
        AuditLog(
            group_id=group.id,
            expense_id=expense.id,
            target_expense_id=None,
            action="expense_deleted",
            transcript=expense.transcript,
            source=expense.source,
            old_values_json=_json_dumps(old_snapshot),
            new_values_json=None,
        )
    )
    session.commit()
    return expense


# ---------------------------------------------------------------------------
# Read models: balances, settlements, UPI deep links, audit
# ---------------------------------------------------------------------------


def _expense_balances(session: Session, group: Group) -> dict[str, int]:
    """Net balances from active expenses only (``paid - owed``)."""
    members = list(group.members)
    active_expenses = session.scalars(
        select(Expense).where(Expense.group_id == group.id, Expense.is_active.is_(True))
    ).all()

    paid: dict[str, int] = {member.id: 0 for member in members}
    owed: dict[str, int] = {member.id: 0 for member in members}
    for expense in active_expenses:
        if expense.payers:
            for contribution in expense.payers:
                paid[contribution.member_id] += contribution.amount_paise
        else:
            # Expenses created before multi-payer support have no payer rows.
            paid[expense.payer_member_id] += expense.total_paise
        shares = json.loads(expense.shares_json)
        for member_id, amount in shares.items():
            owed[member_id] += amount
    return {member.id: paid[member.id] - owed[member.id] for member in members}


def _group_payments(
    session: Session, group_id: str, *, newest_first: bool = False
) -> list[SettlementPayment]:
    order_by = (
        (SettlementPayment.created_at.desc(), SettlementPayment.id.desc())
        if newest_first
        else (SettlementPayment.created_at.asc(), SettlementPayment.id.asc())
    )
    return list(
        session.scalars(
            select(SettlementPayment)
            .where(SettlementPayment.group_id == group_id)
            .order_by(*order_by)
        ).all()
    )


def _balances_with_payments(
    session: Session, group: Group
) -> tuple[dict[str, int], list[SettlementPayment]]:
    """Apply completed payments to expense balances without touching history.

    A transfer from debtor to creditor increases the debtor's balance (they paid
    part of what they owed) and decreases the creditor's balance (they received
    part of what they were owed). The sum remains zero.
    """
    balances = _expense_balances(session, group)
    payments = _group_payments(session, group.id)
    for payment in payments:
        if payment.from_member_id not in balances or payment.to_member_id not in balances:
            raise AssertionError("settlement payment references a missing group member")
        balances[payment.from_member_id] += payment.amount_paise
        balances[payment.to_member_id] -= payment.amount_paise
    if sum(balances.values()) != 0:  # pragma: no cover - invariant
        raise AssertionError("group balances must sum to zero")
    return balances, payments


def group_balances_and_settlements(
    session: Session, group: Group
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    members = list(group.members)
    members_by_id = {member.id: member for member in members}

    balances, _payments = _balances_with_payments(session, group)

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


# ---------------------------------------------------------------------------
# Completed settlement payments
# ---------------------------------------------------------------------------


def _payment_snapshot(
    payment: SettlementPayment, members_by_id: dict[str, Member]
) -> dict[str, Any]:
    return {
        "id": payment.id,
        "from_member_id": payment.from_member_id,
        "from_name": members_by_id[payment.from_member_id].name,
        "to_member_id": payment.to_member_id,
        "to_name": members_by_id[payment.to_member_id].name,
        "amount_paise": payment.amount_paise,
        "method": payment.method,
        "upi_ref": payment.upi_ref,
        "note": payment.note,
        "created_by_user_id": payment.created_by_user_id,
    }


def _payment_rows(
    session: Session, group: Group, payments: Sequence[SettlementPayment]
) -> list[dict[str, Any]]:
    members_by_id = _members_by_id(group)
    creator_ids = {
        payment.created_by_user_id
        for payment in payments
        if payment.created_by_user_id is not None
    }
    users_by_id: dict[str, User] = {}
    if creator_ids:
        users_by_id = {
            user.id: user
            for user in session.scalars(select(User).where(User.id.in_(creator_ids))).all()
        }

    rows: list[dict[str, Any]] = []
    for payment in sorted(
        payments, key=lambda row: (row.created_at, row.id), reverse=True
    ):
        from_member = members_by_id[payment.from_member_id]
        to_member = members_by_id[payment.to_member_id]
        creator = (
            users_by_id.get(payment.created_by_user_id)
            if payment.created_by_user_id is not None
            else None
        )
        rows.append(
            {
                "id": payment.id,
                "group_id": payment.group_id,
                "from_member_id": from_member.id,
                "from_name": from_member.name,
                "to_member_id": to_member.id,
                "to_name": to_member.name,
                "amount_paise": payment.amount_paise,
                "amount_rupees": format_paise_as_rupees(payment.amount_paise),
                "method": payment.method,
                "upi_ref": payment.upi_ref,
                "note": payment.note,
                "created_by_user_id": payment.created_by_user_id,
                "created_by_name": (
                    user_display_name(creator) if creator is not None else None
                ),
                "created_at": _iso_utc(payment.created_at),
            }
        )
    return rows


def record_payment(
    session: Session,
    group: Group,
    *,
    from_member_id: str,
    to_member_id: str,
    amount_paise: int,
    method: str,
    user_id: str,
    upi_ref: str | None = None,
    note: str | None = None,
) -> SettlementPayment:
    """Record a completed payment and let outstanding settlements re-simplify."""
    members_by_id = _members_by_id(group)
    from_member = members_by_id.get(from_member_id)
    if from_member is None:
        raise PaymentValidationError("payer is not a member of this group")
    to_member = members_by_id.get(to_member_id)
    if to_member is None:
        raise PaymentValidationError("recipient is not a member of this group")
    if from_member.id == to_member.id:
        raise PaymentValidationError("payer and recipient must be different members")

    # Serialize balance-dependent payment writes per group on PostgreSQL.
    session.execute(
        select(Group.id).where(Group.id == group.id).with_for_update()
    ).scalar_one()
    balances, _existing_payments = _balances_with_payments(session, group)
    from_balance = balances[from_member.id]
    to_balance = balances[to_member.id]
    if from_balance >= 0:
        raise PaymentConflictError(
            f"{from_member.name} has no outstanding payment to make"
        )
    if to_balance <= 0:
        raise PaymentConflictError(f"{to_member.name} is not owed any money")
    outstanding_from = -from_balance
    if amount_paise > outstanding_from:
        raise PaymentConflictError(
            f"payment exceeds {from_member.name}'s outstanding balance of "
            f"₹{format_paise_as_rupees(outstanding_from)}"
        )
    if amount_paise > to_balance:
        raise PaymentConflictError(
            f"payment exceeds the amount owed to {to_member.name} "
            f"(₹{format_paise_as_rupees(to_balance)})"
        )

    payment = SettlementPayment(
        group_id=group.id,
        from_member_id=from_member.id,
        to_member_id=to_member.id,
        amount_paise=amount_paise,
        method=method,
        upi_ref=upi_ref,
        note=note,
        created_by_user_id=user_id,
    )
    session.add(payment)
    session.flush()
    snapshot = _payment_snapshot(payment, members_by_id)
    session.add(
        AuditLog(
            group_id=group.id,
            action="payment_recorded",
            new_values_json=_json_dumps(snapshot),
        )
    )
    session.commit()
    session.refresh(payment)
    return payment


def undo_payment(
    session: Session, group: Group, payment_id: str, *, user_id: str
) -> None:
    """Remove a recorded payment so its amount returns to outstanding balances."""
    payment = session.scalars(
        select(SettlementPayment)
        .where(
            SettlementPayment.id == payment_id,
            SettlementPayment.group_id == group.id,
        )
        .with_for_update()
    ).first()
    if payment is None:
        raise PaymentNotFoundError(
            f"payment {payment_id!r} was not found in this group"
        )
    if group.owner_user_id != user_id and payment.created_by_user_id != user_id:
        raise PaymentForbiddenError(
            "only the group owner or the person who recorded this payment can undo it"
        )
    members_by_id = _members_by_id(group)
    snapshot = _payment_snapshot(payment, members_by_id)
    session.delete(payment)
    session.add(
        AuditLog(
            group_id=group.id,
            action="payment_undone",
            old_values_json=_json_dumps(snapshot),
        )
    )
    session.commit()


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
            "tax_paise": expense.tax_paise,
            "fee_paise": expense.fee_paise,
            "discount_paise": expense.discount_paise,
            "payer_id": prepared.payer.id,
            "payer_name": prepared.payer.name,
            "payers": [
                {"member_id": member.id, "name": member.name, "amount_paise": amount}
                for member, amount in prepared.payer_contributions
            ],
            "category": prepared.category,
            "version": expense.version,
            "is_correction": expense.is_correction,
            "corrects_expense_id": expense.corrects_expense_id,
            "superseded_expense_id": expense.superseded_by_id,
            "transcript": expense.transcript,
            "items": item_rows,
            "shares": _shares_by_name(prepared.shares_by_member_id, members),
            "balances": _shares_by_name(prepared.balances_by_member_id, members),
            "created_by_user_id": expense.created_by_user_id,
            "created_at": _iso_utc(expense.created_at),
        },
        "balances": balances,
        "settlements": settlements,
    }


def build_group_state(session: Session, group: Group) -> dict[str, Any]:
    balances, settlements = group_balances_and_settlements(session, group)
    members_by_id = _members_by_id(group)
    payments = _group_payments(session, group.id)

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
            "transcript": expense.transcript,
            "category": expense.category,
            "created_by_user_id": expense.created_by_user_id,
            "deleted_at": _iso_utc(expense.deleted_at) if expense.deleted_at else None,
            "created_at": _iso_utc(expense.created_at),
        }
        for expense in expenses
    ]

    category_totals: dict[str, int] = {}
    for expense in expenses:
        if not expense.is_active or expense.deleted_at is not None:
            continue
        label = expense.category or "Other"
        category_totals[label] = category_totals.get(label, 0) + expense.total_paise
    category_rows = [
        {"category": category, "total_paise": total}
        for category, total in sorted(
            category_totals.items(), key=lambda pair: (-pair[1], pair[0])
        )
    ]

    return {
        "id": group.id,
        "name": group.name,
        "members": [
            {
                "id": member.id,
                "name": member.name,
                "upi_id": member.upi_id,
                "user_id": member.user_id,
                "aliases": member_aliases(member),
            }
            for member in group.members
        ],
        "balances": balances,
        "settlements": settlements,
        "payments": _payment_rows(session, group, payments),
        "category_totals": category_rows,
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
