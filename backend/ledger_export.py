"""CSV export of a group's full ledger.

One row per ledger entry with a stable column layout so the file opens cleanly
in Excel/Sheets. Cells that could be interpreted as spreadsheet formulas are
escaped to prevent CSV injection.
"""

from __future__ import annotations

import csv
import io
import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.models import AuditLog, Expense, Group, SettlementPayment

COLUMNS = ("section", "date", "status", "label", "member", "amount_paise")
_FORMULA_PREFIXES = {"=", "+", "-", "@"}


def _safe(value: Any) -> str:
    text = "" if value is None else str(value)
    if text[:1] in _FORMULA_PREFIXES:
        return "'" + text
    return text


def _iso(value: datetime | None) -> str:
    if value is None:
        return ""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def build_group_csv(session: Session, group: Group) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(COLUMNS)

    members = {member.id: member.name for member in group.members}

    expenses = session.scalars(
        select(Expense)
        .where(Expense.group_id == group.id)
        .order_by(Expense.created_at, Expense.id)
    ).all()
    for expense in expenses:
        if expense.deleted_at is not None:
            status = "deleted"
        elif expense.is_active:
            status = "active"
        else:
            status = "superseded"
        writer.writerow(
            [
                "expense",
                _iso(expense.created_at),
                status,
                _safe(expense.merchant or expense.transcript[:80]),
                _safe(members.get(expense.payer_member_id, "")),
                expense.total_paise,
            ]
        )
        if expense.is_active:
            shares = json.loads(expense.shares_json)
            for member_id, amount in sorted(shares.items()):
                writer.writerow(
                    [
                        "share",
                        _iso(expense.created_at),
                        status,
                        f"expense {expense.id[:8]}",
                        _safe(members.get(member_id, member_id)),
                        amount,
                    ]
                )

    payments = session.scalars(
        select(SettlementPayment)
        .where(SettlementPayment.group_id == group.id)
        .order_by(SettlementPayment.created_at, SettlementPayment.id)
    ).all()
    for payment in payments:
        writer.writerow(
            [
                "settlement",
                _iso(payment.created_at),
                "completed",
                _safe(
                    f"{members.get(payment.from_member_id, '?')} -> "
                    f"{members.get(payment.to_member_id, '?')} ({payment.method})"
                ),
                "",
                payment.amount_paise,
            ]
        )

    logs = session.scalars(
        select(AuditLog)
        .where(AuditLog.group_id == group.id)
        .order_by(AuditLog.created_at, AuditLog.id)
    ).all()
    for log in logs:
        writer.writerow(
            [
                "audit",
                _iso(log.created_at),
                _safe(log.action),
                _safe(log.transcript or ""),
                "",
                "",
            ]
        )

    return buffer.getvalue()
