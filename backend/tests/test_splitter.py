"""Pytest suite for the deterministic paise-splitting engine.

Eight tricky edge cases are covered explicitly:

1. Remainder paise distribution + participant input-order independence.
2. Rotated remainder paise spread fairly across items.
3. Exact per-item exclusions.
4. Payer overrides, including a payer excluded from the item they paid for.
5. 1-paise, zero-amount, and micro-bill exactness.
6. Cycle cancellation / already-settled books needing zero transfers.
7. Minimum-transaction simplification that beats naive largest-match greedy.
8. Large amounts beyond IEEE-754 float precision.

Two additional tests guard input validation and the large-group fallback.
"""

import pytest

from backend.splitter import (
    Item,
    Transfer,
    prorate_paise,
    simplify_debts,
    split_bill,
    split_equal,
)


def _assert_settles(balances: dict[str, int], transfers: tuple[Transfer, ...]) -> None:
    """Replay transfers and assert they form a valid, deterministic settlement."""
    net = dict(balances)
    for transfer in transfers:
        assert isinstance(transfer, Transfer)
        assert transfer.debtor != transfer.creditor
        assert type(transfer.amount_paise) is int
        assert transfer.amount_paise > 0
        assert net[transfer.debtor] < 0, "debtor must still owe money before paying"
        assert net[transfer.creditor] > 0, "creditor must still be owed money"
        net[transfer.debtor] += transfer.amount_paise
        net[transfer.creditor] -= transfer.amount_paise
        assert net[transfer.debtor] <= 0, "debtor must never overpay"
        assert net[transfer.creditor] >= 0, "creditor must never be overpaid"
    assert all(value == 0 for value in net.values())
    assert list(transfers) == sorted(
        transfers, key=lambda t: (t.debtor, t.creditor, t.amount_paise)
    )


# Edge case 1: remainder paise and input-order independence.
def test_remainder_paise_are_fully_distributed_and_order_independent():
    participants = ["carol", "alice", "bob"]
    shares = split_equal(10_000, participants)
    assert shares == {"alice": 3_334, "bob": 3_333, "carol": 3_333}
    assert sum(shares.values()) == 10_000
    assert all(type(value) is int for value in shares.values())

    # Participant input order must never change the deterministic result.
    assert split_equal(10_000, ["alice", "bob", "carol"]) == shares

    # Two leftover paise go to the first two participants in canonical order.
    assert split_equal(10_001, ["alice", "bob", "carol"]) == {
        "alice": 3_334,
        "bob": 3_334,
        "carol": 3_333,
    }

    # Explicit rotation moves the starting point predictably.
    assert split_equal(10_000, participants, rotation=1) == {
        "alice": 3_333,
        "bob": 3_334,
        "carol": 3_333,
    }
    assert split_equal(10_000, participants, rotation=2) == {
        "alice": 3_333,
        "bob": 3_333,
        "carol": 3_334,
    }
    assert split_equal(10_000, participants, excluded=("bob",)) == {
        "alice": 5_000,
        "bob": 0,
        "carol": 5_000,
    }


# Edge case 2: rotated remainder paise across items.
def test_remainder_rotation_spreads_extra_paise_across_items():
    participants = ("alice", "bob", "carol")
    items = [Item("tea", 100), Item("coffee", 100), Item("juice", 100)]

    result = split_bill(participants, items, default_payer="alice")

    assert [allocation.shares for allocation in result.items] == [
        {"alice": 34, "bob": 33, "carol": 33},
        {"alice": 33, "bob": 34, "carol": 33},
        {"alice": 33, "bob": 33, "carol": 34},
    ]
    assert result.shares == {"alice": 100, "bob": 100, "carol": 100}
    assert sum(result.shares.values()) == sum(item.amount_paise for item in items)
    assert result.paid == {"alice": 300, "bob": 0, "carol": 0}
    assert result.balances == {"alice": 200, "bob": -100, "carol": -100}
    assert result.settlements == (
        Transfer("bob", "alice", 100),
        Transfer("carol", "alice", 100),
    )
    _assert_settles(result.balances, result.settlements)

    # Disabling rotation is still deterministic, but concentrates the extra
    # paise on alice (34 + 34 + 34 = 102).
    biased = split_bill(
        participants, items, default_payer="alice", rotate_remainders=False
    )
    assert biased.shares == {"alice": 102, "bob": 99, "carol": 99}
    assert sum(biased.shares.values()) == sum(item.amount_paise for item in items)


# Edge case 3: exact item exclusions.
def test_exact_item_exclusions_apply_only_to_the_named_item():
    participants = ["alice", "bob", "carol"]
    items = [
        Item("starter", 1_000),
        Item("biryani", 1_001, excluded=("bob",)),
        Item("dessert", 500, excluded=("alice", "carol")),
    ]

    result = split_bill(participants, items, default_payer="alice")
    starter, biryani, dessert = result.items

    assert starter.shares == {"alice": 334, "bob": 333, "carol": 333}
    # bob is excluded only from the biryani; rotation=1 starts at carol.
    assert biryani.shares == {"alice": 500, "bob": 0, "carol": 501}
    assert dessert.shares == {"alice": 0, "bob": 500, "carol": 0}
    for allocation in result.items:
        assert sum(allocation.shares.values()) == allocation.amount_paise

    assert result.shares == {"alice": 834, "bob": 833, "carol": 834}
    assert result.paid == {"alice": 2_501, "bob": 0, "carol": 0}
    assert result.balances == {"alice": 1_667, "bob": -833, "carol": -834}
    assert result.settlements == (
        Transfer("bob", "alice", 833),
        Transfer("carol", "alice", 834),
    )
    _assert_settles(result.balances, result.settlements)


# Edge case 4: payer overrides and an excluded payer.
def test_payer_overrides_shift_credit_and_payer_may_be_excluded():
    participants = ["alice", "bob", "carol"]
    items = [
        Item("pizza", 900, payer_override="bob"),
        Item("cab", 1_000, excluded=("bob",), payer_override="bob"),
    ]

    result = split_bill(participants, items, default_payer="alice")
    pizza, cab = result.items

    assert pizza.payer_id == "bob"
    assert pizza.shares == {"alice": 300, "bob": 300, "carol": 300}

    assert cab.payer_id == "bob"
    # bob paid for the cab but is excluded from consuming it.
    assert cab.shares == {"alice": 500, "bob": 0, "carol": 500}

    assert result.paid == {"alice": 0, "bob": 1_900, "carol": 0}
    assert result.shares == {"alice": 800, "bob": 300, "carol": 800}
    assert result.balances == {"alice": -800, "bob": 1_600, "carol": -800}
    assert result.settlements == (
        Transfer("alice", "bob", 800),
        Transfer("carol", "bob", 800),
    )
    _assert_settles(result.balances, result.settlements)


# Edge case 5: 1-paise, zero amounts, and a micro-bill.
def test_one_paise_zero_amounts_and_a_micro_bill_are_exact():
    participants = ["alice", "bob", "carol"]

    assert split_equal(1, participants) == {"alice": 1, "bob": 0, "carol": 0}
    assert split_equal(1, participants, rotation=2) == {
        "alice": 0,
        "bob": 0,
        "carol": 1,
    }
    assert sum(split_equal(1, participants).values()) == 1
    assert split_equal(0, participants) == {"alice": 0, "bob": 0, "carol": 0}
    # A zero amount is safe even if every participant is excluded.
    assert split_equal(0, ["alice"], excluded=["alice"]) == {"alice": 0}

    items = [Item("pin", 1), Item("button", 2), Item("nothing", 0)]
    result = split_bill(participants, items, default_payer="alice")

    # Item 0 rotation 0: alice gets the single paise.
    assert result.items[0].shares == {"alice": 1, "bob": 0, "carol": 0}
    # Item 1 rotation 1: two leftover paise go to bob and carol.
    assert result.items[1].shares == {"alice": 0, "bob": 1, "carol": 1}
    assert result.items[2].shares == {"alice": 0, "bob": 0, "carol": 0}
    assert result.shares == {"alice": 1, "bob": 1, "carol": 1}
    assert result.paid == {"alice": 3, "bob": 0, "carol": 0}
    assert result.balances == {"alice": 2, "bob": -1, "carol": -1}
    assert result.settlements == (
        Transfer("bob", "alice", 1),
        Transfer("carol", "alice", 1),
    )
    assert all(transfer.amount_paise > 0 for transfer in result.settlements)
    _assert_settles(result.balances, result.settlements)


# Edge case 6: cycle cancellation / already-settled books.
def test_cycle_cancellation_and_balanced_books_settle_to_nothing():
    participants = ["alice", "bob", "carol"]
    # Gross obligations form a 3-cycle: bob owes alice, carol owes bob, and
    # alice owes carol. Net balances are all zero, so zero transfers are needed.
    items = [
        Item("alice-fronted-bob", 500, participants=("bob",), payer_override="alice"),
        Item("bob-fronted-carol", 500, participants=("carol",), payer_override="bob"),
        Item("carol-fronted-alice", 500, participants=("alice",), payer_override="carol"),
    ]

    result = split_bill(participants, items, default_payer="alice")

    assert result.shares == {"alice": 500, "bob": 500, "carol": 500}
    assert result.paid == {"alice": 500, "bob": 500, "carol": 500}
    assert result.balances == {"alice": 0, "bob": 0, "carol": 0}
    assert result.settlements == ()

    assert simplify_debts({}) == ()
    assert simplify_debts({"alice": 0, "bob": 0, "carol": 0}) == ()
    assert simplify_debts({"alice": 300, "bob": 0, "carol": -300}) == (
        Transfer("carol", "alice", 300),
    )


# Edge case 7: exact minimum transactions, beating naive greedy.
def test_minimum_transaction_simplification_beats_naive_greedy():
    # d2 owes 1300 and c0 is owed 1300, so {d2, c0} settles in isolation with
    # 1 transfer while {d0, d1, c1} needs 2 more: 3 transfers total. Naive
    # largest-debtor vs largest-creditor greedy instead crosses c0 and c1 and
    # needs 4 transfers.
    balances = {
        "c0": 1_300,
        "c1": 3_200,
        "d0": -2_400,
        "d1": -800,
        "d2": -1_300,
    }

    transfers = simplify_debts(balances)

    assert len(transfers) == 3
    assert transfers == (
        Transfer("d0", "c1", 2_400),
        Transfer("d1", "c1", 800),
        Transfer("d2", "c0", 1_300),
    )
    assert simplify_debts(balances) == transfers
    _assert_settles(balances, transfers)


# Edge case 8: large amounts beyond float precision.
def test_large_paise_amounts_stay_exact_beyond_float_precision():
    amount = 2**53 + 1
    assert int(float(amount)) != amount  # a float would silently corrupt this

    # Divisible by 3: every participant gets exactly 3002399751580331 paise.
    assert split_equal(amount, ["alice", "bob", "carol"]) == {
        "alice": 3_002_399_751_580_331,
        "bob": 3_002_399_751_580_331,
        "carol": 3_002_399_751_580_331,
    }

    first = 2**53 + 1
    second = 2**53 + 5
    result = split_bill(
        ["alice", "bob", "carol"],
        [Item("gold", first), Item("silver", second)],
        default_payer="alice",
    )

    assert result.items[0].shares == {
        "alice": 3_002_399_751_580_331,
        "bob": 3_002_399_751_580_331,
        "carol": 3_002_399_751_580_331,
    }
    # Second item: base 3002399751580332, one remainder paise rotated to bob.
    assert result.items[1].shares == {
        "alice": 3_002_399_751_580_332,
        "bob": 3_002_399_751_580_333,
        "carol": 3_002_399_751_580_332,
    }

    total = first + second
    assert result.shares == {
        "alice": 6_004_799_503_160_663,
        "bob": 6_004_799_503_160_664,
        "carol": 6_004_799_503_160_663,
    }
    assert result.paid == {"alice": total, "bob": 0, "carol": 0}
    assert result.balances == {
        "alice": 12_009_599_006_321_327,
        "bob": -6_004_799_503_160_664,
        "carol": -6_004_799_503_160_663,
    }
    assert sum(result.shares.values()) == total
    assert sum(result.balances.values()) == 0
    _assert_settles(result.balances, result.settlements)


# Guard: strict boundary validation.
def test_validation_rejects_unsafe_amounts_and_bad_references():
    participants = ["alice", "bob"]

    for bad_amount, error in [
        (100.5, TypeError),
        (True, TypeError),
        ("100", TypeError),
        (-1, ValueError),
    ]:
        with pytest.raises(error):
            split_equal(bad_amount, participants)  # type: ignore[arg-type]

    with pytest.raises(ValueError):
        split_equal(100, [])
    with pytest.raises(ValueError):
        split_equal(100, ["alice", "alice"])
    with pytest.raises(TypeError):
        split_equal(100, "alice")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        split_equal(100, participants, excluded=["carol"])
    with pytest.raises(ValueError):
        split_equal(100, participants, excluded=["alice", "bob"])
    with pytest.raises(TypeError):
        split_equal(100, participants, rotation=1.5)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        split_equal(100, participants, excluded="alice")  # type: ignore[arg-type]

    with pytest.raises(ValueError):
        simplify_debts({"alice": 500, "bob": -400})  # does not sum to zero
    with pytest.raises(TypeError):
        simplify_debts({"alice": 500.0, "bob": -500})
    with pytest.raises(TypeError):
        simplify_debts({"alice": True, "bob": -1})

    with pytest.raises(ValueError):
        split_bill(participants, [Item("x", 100)], default_payer="carol")
    with pytest.raises(ValueError):
        split_bill(
            participants,
            [Item("x", 100, payer_override="carol")],
            default_payer="alice",
        )
    with pytest.raises(ValueError):
        split_bill(
            participants,
            [Item("x", 100, excluded=("alice", "bob"))],
            default_payer="alice",
        )
    with pytest.raises(ValueError):
        split_bill(
            participants,
            [Item("x", 100, participants=("carol",))],
            default_payer="alice",
        )
    with pytest.raises(ValueError):
        split_bill(
            participants,
            [Item("x", 100, participants=("alice", "alice"))],
            default_payer="alice",
        )
    with pytest.raises(ValueError):
        split_bill(
            participants,
            [Item("x", 100, participants=())],
            default_payer="alice",
        )
    with pytest.raises(TypeError):
        split_bill(participants, [Item("x", 100.0)], default_payer="alice")
    with pytest.raises(ValueError):
        split_bill(participants, [Item("", 100)], default_payer="alice")
    with pytest.raises(TypeError):
        split_bill(participants, ["not-an-item"], default_payer="alice")  # type: ignore[list-item]


# Guard: groups above the exact-DP threshold still settle completely.
def test_large_group_above_exact_threshold_falls_back_to_valid_greedy():
    balances = {"creditor": 16 * 100}
    for index in range(16):
        balances[f"debtor-{index:02d}"] = -100
    assert sum(balances.values()) == 0
    assert sum(1 for value in balances.values() if value != 0) == 17

    transfers = simplify_debts(balances)

    assert len(transfers) == 16
    assert simplify_debts(balances) == transfers
    assert all(transfer.creditor == "creditor" for transfer in transfers)
    assert all(transfer.amount_paise == 100 for transfer in transfers)
    _assert_settles(balances, transfers)


# Unequal splits: exact paise, weights, and percentages stay exact.
def test_unequal_shares_weights_and_percentages_are_exact():
    participants = ["alice", "bob", "carol"]

    exact = split_bill(
        participants,
        [Item("dinner", 100, exact_shares={"alice": 70, "bob": 30})],
        default_payer="alice",
    )
    assert exact.shares == {"alice": 70, "bob": 30, "carol": 0}

    weighted = split_bill(
        participants,
        [Item("dinner", 100, weights={"alice": 2, "bob": 1})],
        default_payer="alice",
    )
    assert weighted.shares == {"alice": 67, "bob": 33, "carol": 0}

    percentage = split_bill(
        participants,
        [Item("dinner", 101, percentages={"alice": 60, "bob": 40})],
        default_payer="alice",
    )
    assert percentage.shares == {"alice": 61, "bob": 40, "carol": 0}
    assert sum(percentage.shares.values()) == 101

    with pytest.raises(ValueError):
        # Exact shares must reconcile with the item amount.
        split_bill(
            participants,
            [Item("dinner", 100, exact_shares={"alice": 70})],
            default_payer="alice",
        )
    with pytest.raises(ValueError):
        # Percentages must sum to 100.
        split_bill(
            participants,
            [Item("dinner", 100, percentages={"alice": 60, "bob": 30})],
            default_payer="alice",
        )
    with pytest.raises(ValueError):
        # Only one share mode per item.
        split_bill(
            participants,
            [Item("dinner", 100, weights={"alice": 1}, exact_shares={"alice": 100})],
            default_payer="alice",
        )
    with pytest.raises(ValueError):
        # A mode may not reference an excluded participant.
        split_bill(
            participants,
            [Item("dinner", 100, weights={"alice": 1}, excluded=("alice",))],
            default_payer="alice",
        )
    with pytest.raises(ValueError):
        # Unknown participants are rejected.
        split_bill(
            participants,
            [Item("dinner", 100, weights={"zed": 1})],
            default_payer="alice",
        )


# Prorated adjustments (tax/fee/discount) stay exact and deterministic.
def test_prorate_distributes_proportionally_with_rotated_remainders():
    weights = {"alice": 1, "bob": 1, "carol": 1}

    assert prorate_paise(weights, 100) == {"alice": 34, "bob": 33, "carol": 33}
    assert prorate_paise(weights, 100, rotation=1) == {"alice": 33, "bob": 34, "carol": 33}
    assert prorate_paise(weights, 100, rotation=2) == {"alice": 33, "bob": 33, "carol": 34}
    assert sum(prorate_paise(weights, 100).values()) == 100

    weighted = {"alice": 3, "bob": 1}
    assert prorate_paise(weighted, 100) == {"alice": 75, "bob": 25}

    # Discounts are distributed by magnitude and returned negative.
    assert prorate_paise(weights, -100) == {"alice": -34, "bob": -33, "carol": -33}
    assert sum(prorate_paise({"a": 2, "b": 3}, -101).values()) == -101

    assert prorate_paise({"a": 0, "b": 0}, 0) == {"a": 0, "b": 0}
    with pytest.raises(ValueError):
        prorate_paise({"a": 0, "b": 0}, 1)
    with pytest.raises(ValueError):
        prorate_paise({"a": -1}, 1)
    with pytest.raises(TypeError):
        prorate_paise({"a": 1}, 1.0)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        prorate_paise({"a": 1}, True)  # type: ignore[arg-type]
