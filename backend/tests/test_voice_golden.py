"""Golden Hinglish/English transcripts for the deterministic offline extractor.

These pin the behaviour the app relies on when no LLM is configured (or the
LLM is unreachable): payer, exact integer-paise totals, item amounts,
exclusions, and correction markers. Every expected amount is exact paise.
"""

from __future__ import annotations

import pytest

from backend.voice import FallbackExpenseExtractor

GOLDEN_CASES = [
    pytest.param(
        "Rahul ne 1200 rupees diye. Paneer tikka 400, biryani 500, beer 300. "
        "Aman ko beer se exclude karo. Rahul, Priya, Aman share karenge.",
        {
            "payer_name": "Rahul",
            "total_paise": 120_000,
            "participants": ["Rahul", "Priya", "Aman"],
            "items": [
                ("Paneer tikka", 40_000, []),
                ("biryani", 50_000, []),
                ("beer", 30_000, ["Aman"]),
            ],
        },
        id="hinglish-item-exclusion",
    ),
    pytest.param(
        "Priya paid 900. Paneer 400, biryani 500. Priya, Aman share karenge.",
        {
            "payer_name": "Priya",
            "total_paise": 90_000,
            "participants": ["Priya", "Aman"],
            "items": [("Paneer", 40_000, []), ("biryani", 50_000, [])],
        },
        id="english-payer-and-sharers",
    ),
    pytest.param(
        "Merchant: Dhaba. Rahul paid 1200 rupees. Paneer 400, biryani 500, beer 300. "
        "Aman ne beer nahi piya. Rahul, Priya, Aman share karenge.",
        {
            "payer_name": "Rahul",
            "merchant": "Dhaba",
            "total_paise": 120_000,
            "participants": ["Rahul", "Priya", "Aman"],
            "items": [
                ("Paneer", 40_000, []),
                ("biryani", 50_000, []),
                ("beer", 30_000, ["Aman"]),
            ],
        },
        id="merchant-and-negated-item",
    ),
    pytest.param(
        "Correction: Rahul ne 1250 rupees diye. Paneer tikka 400, biryani 500, "
        "beer 350. Rahul, Priya share karenge.",
        {
            "payer_name": "Rahul",
            "total_paise": 125_000,
            "participants": ["Rahul", "Priya"],
            "is_correction": True,
            "items": [
                ("Paneer tikka", 40_000, []),
                ("biryani", 50_000, []),
                ("beer", 35_000, []),
            ],
        },
        id="correction-marker",
    ),
    pytest.param(
        "Rahul paid 1,200 rupees. Paneer 400, biryani 500, beer 300. "
        "Rahul, Priya, Aman share karenge.",
        {
            "payer_name": "Rahul",
            "total_paise": 120_000,
            "participants": ["Rahul", "Priya", "Aman"],
        },
        id="comma-separated-rupees",
    ),
    pytest.param(
        "Rahul ne ₹1200 diye. Paneer 400, biryani 500, beer 300. "
        "Rahul, Priya share karenge.",
        {
            "payer_name": "Rahul",
            "total_paise": 120_000,
            "participants": ["Rahul", "Priya"],
        },
        id="rupee-symbol",
    ),
    pytest.param(
        "Rahul paid 500. Rahul share karega.",
        {
            "payer_name": "Rahul",
            "total_paise": 50_000,
            "participants": ["Rahul"],
            "items": [],
        },
        id="single-participant-without-items",
    ),
    pytest.param(
        "Rahul ne 1200 rupees diye. Paneer tikka 400, biryani 500, beer 300. "
        "Aman ko poore bill se exclude karo. Rahul, Priya, Aman share karenge.",
        {
            "payer_name": "Rahul",
            "total_paise": 120_000,
            "participants": ["Rahul", "Priya", "Aman"],
            "exclusions": ["Aman"],
        },
        id="bill-level-exclusion",
    ),
]


@pytest.mark.parametrize(("transcript", "expected"), GOLDEN_CASES)
def test_offline_parser_golden_transcripts(transcript: str, expected: dict):
    parsed = FallbackExpenseExtractor().extract(
        transcript, member_names=["Rahul", "Priya", "Aman"]
    )

    assert parsed.payer_name == expected["payer_name"]
    assert parsed.total_paise == expected["total_paise"]
    assert parsed.participants == expected["participants"]
    assert parsed.merchant == expected.get("merchant")
    assert parsed.is_correction is expected.get("is_correction", False)
    if "exclusions" in expected:
        assert parsed.exclusions == expected["exclusions"]
    if "items" in expected:
        assert [
            (item.name, item.amount_paise, item.excluded) for item in parsed.items
        ] == expected["items"]

    # Money is always exact integer paise, and itemized bills reconcile with
    # the spoken total.
    assert all(type(item.amount_paise) is int for item in parsed.items)
    if parsed.total_paise is not None and parsed.items:
        assert sum(item.amount_paise for item in parsed.items) == parsed.total_paise
