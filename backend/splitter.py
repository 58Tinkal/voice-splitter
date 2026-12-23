"""Deterministic, integer-only (paise) bill-splitting engine.

Conventions
-----------
* Money is always an ``int`` number of paise (1 INR = 100 paise). ``float``,
  ``Decimal``, strings and ``bool`` are rejected at the boundary.
* Participant IDs are opaque, non-empty strings. Remainder paise are assigned
  in lexicographic participant order, never randomly.
* ``balance = paid - owed``: positive means the participant is a creditor and
  must receive money; negative means the participant is a debtor and must pay.
* Every public function is pure and deterministic: the same inputs always
  produce the same output. Participant input order never changes the result.

This module has no third-party dependencies and does no I/O.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

__all__ = [
    "BillSplit",
    "Item",
    "ItemSplit",
    "Transfer",
    "prorate_paise",
    "simplify_debts",
    "split_bill",
    "split_equal",
]

# Above this many non-zero balances the exact O(n * 2**n) solver is replaced by
# the deterministic greedy cash-flow fallback (still at most n - 1 transfers).
_MAX_EXACT_BALANCES = 16


@dataclass(frozen=True)
class Item:
    """A single line item on a bill.

    Attributes:
        name: Non-empty human-readable label.
        amount_paise: Line total in integer paise (>= 0).
        excluded: Participants who must not share this item.
        payer_override: Participant who paid for this item instead of the
            bill's default payer. The payer does not have to consume the item
            (for example, someone paying for a gift they are excluded from).
        participants: Optional explicit subset of bill participants allowed to
            share this item. ``None`` means all bill participants. ``excluded``
            is applied after this subset is selected.
        exact_shares: Optional exact paise per participant. Must sum to
            ``amount_paise`` and may only name eligible participants.
        weights: Optional relative weights (for example, "pays double").
            Allocated proportionally with deterministically rotated remainders.
        percentages: Optional integer percentages summing to 100, allocated
            like weights. At most one of ``exact_shares``, ``weights`` and
            ``percentages`` may be set.
    """

    name: str
    amount_paise: int
    excluded: tuple[str, ...] = ()
    payer_override: str | None = None
    participants: tuple[str, ...] | None = None
    exact_shares: Mapping[str, int] | None = None
    weights: Mapping[str, int] | None = None
    percentages: Mapping[str, int] | None = None


@dataclass(frozen=True)
class Transfer:
    """A single settlement payment from a debtor to a creditor."""

    debtor: str
    creditor: str
    amount_paise: int


@dataclass(frozen=True)
class ItemSplit:
    """How one item was allocated.

    ``shares`` contains every bill participant; excluded participants have a
    share of ``0``. ``sum(shares.values()) == amount_paise`` always holds.
    """

    name: str
    amount_paise: int
    payer_id: str
    shares: dict[str, int]


@dataclass(frozen=True)
class BillSplit:
    """Full deterministic result for a bill.

    * ``shares``: total amount owed by each participant.
    * ``paid``: total amount paid by each participant.
    * ``balances``: ``paid - shares`` per participant (positive = creditor).
    * ``settlements``: minimum-transaction transfers that settle all balances.
    * ``items``: per-item allocation details.
    """

    shares: dict[str, int]
    paid: dict[str, int]
    balances: dict[str, int]
    settlements: tuple[Transfer, ...]
    items: tuple[ItemSplit, ...]


def _validate_int(value: object, *, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(
            f"{field} must be an integer number of paise, "
            f"got {type(value).__name__}"
        )
    return value


def _validate_paise(value: object, *, field: str) -> int:
    amount = _validate_int(value, field=field)
    if amount < 0:
        raise ValueError(f"{field} must be >= 0, got {amount}")
    return amount


def _validate_id(value: object, *, field: str = "participant id") -> str:
    if not isinstance(value, str):
        raise TypeError(f"{field} must be a string, got {type(value).__name__}")
    if not value.strip():
        raise ValueError(f"{field} must not be empty")
    return value


def _normalise_participants(participants: Sequence[str]) -> tuple[str, ...]:
    if isinstance(participants, (str, bytes)):
        raise TypeError("participants must be a sequence of participant ids, not a string")
    try:
        raw = tuple(participants)
    except TypeError as exc:
        raise TypeError("participants must be an iterable of participant ids") from exc
    if not raw:
        raise ValueError("participants must not be empty")
    seen: set[str] = set()
    for participant in raw:
        _validate_id(participant, field="participant id")
        if participant in seen:
            raise ValueError(f"duplicate participant id: {participant!r}")
        seen.add(participant)
    return raw


def _normalise_exclusions(
    excluded: Iterable[str] | None, *, participants: Sequence[str]
) -> frozenset[str]:
    if excluded is None:
        return frozenset()
    if isinstance(excluded, (str, bytes)):
        raise TypeError("excluded must be an iterable of participant ids, not a string")
    try:
        raw = tuple(excluded)
    except TypeError as exc:
        raise TypeError("excluded must be an iterable of participant ids") from exc
    known = set(participants)
    result: set[str] = set()
    for participant in raw:
        _validate_id(participant, field="excluded participant id")
        if participant not in known:
            raise ValueError(
                f"excluded participant {participant!r} is not part of the bill"
            )
        result.add(participant)
    return frozenset(result)


def _normalise_share_map(
    shares: Mapping[str, int], *, eligible: Sequence[str], field: str
) -> dict[str, int]:
    if not isinstance(shares, Mapping):
        raise TypeError(f"{field} must be a mapping of participant id to paise")
    if not shares:
        raise ValueError(f"{field} must not be empty")
    eligible_set = set(eligible)
    result: dict[str, int] = {}
    for participant, value in shares.items():
        _validate_id(participant, field=f"{field} participant id")
        if participant not in eligible_set:
            raise ValueError(
                f"{field} references {participant!r}, who is not eligible for this item"
            )
        if participant in result:
            raise ValueError(f"{field} lists {participant!r} twice")
        result[participant] = _validate_paise(
            value, field=f"{field} amount for {participant!r}"
        )
    return result


def _allocate_equal(
    amount: int, eligible_sorted: Sequence[str], rotation: int
) -> dict[str, int]:
    """Split ``amount`` over sorted eligible participants with rotation."""
    count = len(eligible_sorted)
    base, remainder = divmod(amount, count)
    allocation = {participant: base for participant in eligible_sorted}
    if remainder:
        start = rotation % count
        for offset in range(remainder):
            allocation[eligible_sorted[(start + offset) % count]] += 1
    return allocation


def prorate_paise(
    weights: Mapping[str, int], amount_paise: int, *, rotation: int = 0
) -> dict[str, int]:
    """Distribute ``amount_paise`` proportionally to integer ``weights``.

    Uses the largest-remainder method: each participant gets
    ``floor(weight * amount / total_weight)`` and the leftover paise are handed
    out one each, ordered by descending remainder and starting at ``rotation``
    in lexicographic order for ties. The allocation always sums exactly to
    ``amount_paise``.

    Negative amounts (for example a discount) are distributed by magnitude and
    returned negative. Weights must be non-negative integers; a non-zero amount
    over zero total weight raises ``ValueError``. ``bool`` and ``float`` are
    rejected like every other money input.
    """
    if not isinstance(weights, Mapping):
        raise TypeError("weights must be a mapping of participant id to weight")
    checked: dict[str, int] = {}
    for participant, weight in weights.items():
        _validate_id(participant, field="participant id")
        checked[participant] = _validate_paise(weight, field=f"weight for {participant!r}")
    amount = _validate_int(amount_paise, field="amount_paise")
    rotation_int = _validate_int(rotation, field="rotation")

    names = sorted(checked)
    total_weight = sum(checked.values())
    if total_weight == 0:
        if amount == 0:
            return {name: 0 for name in names}
        raise ValueError("cannot prorate a non-zero amount over zero total weight")

    sign = -1 if amount < 0 else 1
    magnitude = abs(amount)
    allocation = {name: 0 for name in names}
    remainders: list[tuple[int, int, str]] = []
    for position, name in enumerate(names):
        base, remainder = divmod(checked[name] * magnitude, total_weight)
        allocation[name] = base
        # First sort by largest remainder, then by rotated lexicographic order.
        remainders.append((-remainder, (position - rotation_int) % len(names), name))

    leftover = magnitude - sum(allocation.values())
    remainders.sort()
    for _, _, name in remainders[:leftover]:
        allocation[name] += 1

    if sign < 0:
        return {name: -value for name, value in allocation.items()}
    return allocation


def split_equal(
    amount_paise: int,
    participants: Sequence[str],
    *,
    excluded: Iterable[str] = (),
    rotation: int = 0,
) -> dict[str, int]:
    """Split ``amount_paise`` equally among the eligible participants.

    Each eligible participant receives ``amount_paise // n`` paise. The
    ``amount_paise % n`` leftover paise are handed out one each, starting at
    index ``rotation % n`` in the lexicographically sorted list of eligible
    participants and wrapping around if needed.

    The returned mapping contains every supplied participant (sorted by ID);
    excluded participants receive ``0``. A positive amount with zero eligible
    participants raises ``ValueError``; a zero amount is valid and yields all
    zeros.
    """
    amount = _validate_paise(amount_paise, field="amount_paise")
    people = _normalise_participants(participants)
    rotation_int = _validate_int(rotation, field="rotation")
    excluded_set = _normalise_exclusions(excluded, participants=people)

    eligible = sorted(p for p in people if p not in excluded_set)
    result = {p: 0 for p in sorted(people)}
    if not eligible:
        if amount == 0:
            return result
        raise ValueError("cannot split a positive amount among zero eligible participants")

    result.update(_allocate_equal(amount, eligible, rotation_int))
    return result


def split_bill(
    participants: Sequence[str],
    items: Sequence[Item],
    *,
    default_payer: str,
    rotate_remainders: bool = True,
) -> BillSplit:
    """Deterministically split a bill made of ``Item`` objects.

    For every item:

    1. The consumer pool is ``item.participants`` (or all bill participants if
       ``None``), minus ``item.excluded``.
    2. The payer is ``item.payer_override`` if set, otherwise ``default_payer``.
    3. The item amount is split equally with remainder paise distributed as in
       :func:`split_equal`. When ``rotate_remainders`` is true (the default),
       the rotation offset is the item's position in ``items`` so extra paise
       rotate fairly across items.

    ``shares`` are accumulated per participant, ``paid`` is accumulated per
    payer, and ``balances = paid - shares``. Because each item is fully paid
    and fully allocated, ``sum(balances.values()) == 0`` always holds.
    """
    people = _normalise_participants(participants)
    known = set(people)
    _validate_id(default_payer, field="default_payer")
    if default_payer not in known:
        raise ValueError(f"default_payer {default_payer!r} is not a participant")
    if not isinstance(rotate_remainders, bool):
        raise TypeError("rotate_remainders must be a bool")
    if isinstance(items, (str, bytes)):
        raise TypeError("items must be a sequence of Item objects")
    try:
        item_sequence = tuple(items)
    except TypeError as exc:
        raise TypeError("items must be an iterable of Item objects") from exc

    ordered_people = sorted(people)
    shares = {p: 0 for p in ordered_people}
    paid = {p: 0 for p in ordered_people}
    allocations: list[ItemSplit] = []

    for index, item in enumerate(item_sequence):
        if not isinstance(item, Item):
            raise TypeError(f"items[{index}] must be an Item, got {type(item).__name__}")
        if not isinstance(item.name, str):
            raise TypeError(f"items[{index}].name must be a string")
        if not item.name.strip():
            raise ValueError(f"items[{index}].name must not be empty")
        amount = _validate_paise(item.amount_paise, field=f"items[{index}].amount_paise")

        if item.participants is None:
            consumer_pool = list(people)
        else:
            if isinstance(item.participants, (str, bytes)):
                raise TypeError("item.participants must be a sequence of participant ids")
            try:
                raw_subset = tuple(item.participants)
            except TypeError as exc:
                raise TypeError(
                    "item.participants must be an iterable of participant ids"
                ) from exc
            if not raw_subset:
                raise ValueError(f"items[{index}].participants must not be empty")
            consumer_pool = []
            for participant in raw_subset:
                _validate_id(participant, field="item participant id")
                if participant not in known:
                    raise ValueError(
                        f"item {item.name!r} references unknown participant "
                        f"{participant!r}"
                    )
                if participant in consumer_pool:
                    raise ValueError(
                        f"item {item.name!r} lists participant {participant!r} twice"
                    )
                consumer_pool.append(participant)

        excluded = _normalise_exclusions(item.excluded, participants=people)
        eligible = sorted(p for p in consumer_pool if p not in excluded)
        if not eligible and amount > 0:
            raise ValueError(f"item {item.name!r} has no eligible participants")

        if item.payer_override is None:
            payer = default_payer
        else:
            payer = item.payer_override
            _validate_id(payer, field="payer_override")
            if payer not in known:
                raise ValueError(f"payer_override {payer!r} is not a participant")

        item_shares = {p: 0 for p in ordered_people}
        rotation = index if rotate_remainders else 0
        modes = [
            mode
            for mode in (item.exact_shares, item.weights, item.percentages)
            if mode is not None
        ]
        if len(modes) > 1:
            raise ValueError(
                f"item {item.name!r} can use only one of exact_shares, weights, percentages"
            )
        if item.exact_shares is not None:
            exact = _normalise_share_map(
                item.exact_shares, eligible=eligible, field=f"item {item.name!r} exact_shares"
            )
            exact_total = sum(exact.values())
            if exact_total != amount:
                raise ValueError(
                    f"item {item.name!r} exact_shares sum to {exact_total}, "
                    f"expected {amount}"
                )
            item_shares.update(exact)
        elif item.percentages is not None:
            percentages = _normalise_share_map(
                item.percentages, eligible=eligible, field=f"item {item.name!r} percentages"
            )
            if sum(percentages.values()) != 100:
                raise ValueError(
                    f"item {item.name!r} percentages must sum to 100, "
                    f"got {sum(percentages.values())}"
                )
            item_shares.update(prorate_paise(percentages, amount, rotation=rotation))
        elif item.weights is not None:
            weights = _normalise_share_map(
                item.weights, eligible=eligible, field=f"item {item.name!r} weights"
            )
            item_shares.update(prorate_paise(weights, amount, rotation=rotation))
        elif eligible:
            item_shares.update(_allocate_equal(amount, eligible, rotation))

        allocations.append(
            ItemSplit(
                name=item.name,
                amount_paise=amount,
                payer_id=payer,
                shares=item_shares,
            )
        )
        paid[payer] += amount
        for participant, share in item_shares.items():
            shares[participant] += share

    balances = {p: paid[p] - shares[p] for p in ordered_people}
    if sum(balances.values()) != 0:  # pragma: no cover - defensive invariant
        raise AssertionError("internal invariant violated: balances must sum to zero")

    return BillSplit(
        shares=shares,
        paid=paid,
        balances=balances,
        settlements=simplify_debts(balances),
        items=tuple(allocations),
    )


def simplify_debts(balances: Mapping[str, int]) -> tuple[Transfer, ...]:
    """Settle net balances using the minimum possible number of transfers.

    ``balances`` maps participant ID -> net balance in integer paise, where a
    positive balance is a creditor (must receive) and a negative balance is a
    debtor (must pay). The balances must sum to exactly zero; zero balances
    are ignored.

    For up to :data:`_MAX_EXACT_BALANCES` (16) non-zero balances an exact
    bitmask dynamic program partitions the participants into the maximum number
    of independent zero-sum groups. A group of ``k`` participants always needs
    exactly ``k - 1`` transfers, so this minimises the total transfer count.
    Larger inputs fall back to the deterministic largest-debtor /
    largest-creditor cash-flow greedy algorithm, which produces at most
    ``n - 1`` transfers.

    Transfers are returned sorted by ``(debtor, creditor, amount_paise)`` and
    every amount is a positive integer number of paise.
    """
    if not isinstance(balances, Mapping):
        raise TypeError("balances must be a mapping of participant id to paise")
    checked: dict[str, int] = {}
    for participant, value in balances.items():
        _validate_id(participant, field="balance participant id")
        checked[participant] = _validate_int(
            value, field=f"balance for {participant!r}"
        )

    total = sum(checked.values())
    if total != 0:
        raise ValueError(f"balances must sum to zero, got {total}")

    non_zero = sorted((p, amount) for p, amount in checked.items() if amount != 0)
    if not non_zero:
        return ()

    if len(non_zero) <= _MAX_EXACT_BALANCES:
        transfers = _settle_minimum_exact(non_zero)
    else:
        transfers = _settle_greedy(non_zero)
    return tuple(sorted(transfers, key=lambda t: (t.debtor, t.creditor, t.amount_paise)))


def _settle_minimum_exact(non_zero: Sequence[tuple[str, int]]) -> list[Transfer]:
    """Exact minimum-transfer settlement via maximum zero-sum partitioning."""
    count = len(non_zero)
    ids = [participant for participant, _ in non_zero]
    amounts = [amount for _, amount in non_zero]
    size = 1 << count

    subset_sum = [0] * size
    for mask in range(1, size):
        lsb = mask & -mask
        index = lsb.bit_length() - 1
        subset_sum[mask] = subset_sum[mask ^ lsb] + amounts[index]

    # dp[mask] = maximum number of zero-sum groups that can be formed using the
    # elements in ``mask``. Removing the last-added element ``i`` leaves
    # ``mask ^ (1 << i)``; whenever ``mask`` sums to zero it closes one group.
    dp = [0] * size
    choice = [0] * size
    for mask in range(1, size):
        best = -1
        best_index = 0
        remaining = mask
        while remaining:
            bit = remaining & -remaining
            index = bit.bit_length() - 1
            candidate = dp[mask ^ bit]
            if candidate > best:
                best = candidate
                best_index = index
            remaining ^= bit
        dp[mask] = best + (1 if subset_sum[mask] == 0 else 0)
        choice[mask] = best_index

    # Reconstruct the element ordering in reverse, then cut it at every prefix
    # whose sum is zero. Each slice is an independent zero-sum group.
    order_reversed: list[int] = []
    mask = size - 1
    while mask:
        index = choice[mask]
        order_reversed.append(index)
        mask ^= 1 << index
    order = order_reversed[::-1]

    groups: list[list[tuple[str, int]]] = []
    current: list[tuple[str, int]] = []
    running = 0
    for index in order:
        current.append((ids[index], amounts[index]))
        running += amounts[index]
        if running == 0:
            groups.append(current)
            current = []
    if current or running != 0:  # pragma: no cover - defensive invariant
        raise AssertionError("internal invariant violated while partitioning balances")

    transfers: list[Transfer] = []
    for group in groups:
        transfers.extend(_settle_greedy(group))
    return transfers


def _settle_greedy(group: Sequence[tuple[str, int]]) -> list[Transfer]:
    """Settle one zero-sum group by matching largest debtor to largest creditor.

    On a group with no proper zero-sum subset this emits exactly ``k - 1``
    transfers. Tie-breaking is deterministic: larger amount first, then
    lexicographically smaller participant ID.
    """
    debtors = sorted(
        ([participant, -amount] for participant, amount in group if amount < 0),
        key=lambda row: (-row[1], row[0]),
    )
    creditors = sorted(
        ([participant, amount] for participant, amount in group if amount > 0),
        key=lambda row: (-row[1], row[0]),
    )

    transfers: list[Transfer] = []
    debtor_index = 0
    creditor_index = 0
    while debtor_index < len(debtors) and creditor_index < len(creditors):
        debtor = debtors[debtor_index]
        creditor = creditors[creditor_index]
        payment = min(debtor[1], creditor[1])
        transfers.append(Transfer(debtor=debtor[0], creditor=creditor[0], amount_paise=payment))
        debtor[1] -= payment
        creditor[1] -= payment
        if debtor[1] == 0:
            debtor_index += 1
        if creditor[1] == 0:
            creditor_index += 1
    return transfers
