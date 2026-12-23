"""Deterministic expense categories and keyword classification.

The LLM may suggest a category, but the fallback classifier here is pure and
keyword-based so it never depends on a provider being available.
"""

from __future__ import annotations

CATEGORIES = (
    "Food & Dining",
    "Travel & Cab",
    "Rent & Utilities",
    "Groceries",
    "Entertainment",
    "Shopping",
    "Other",
)

_KEYWORDS: dict[str, tuple[str, ...]] = {
    "Food & Dining": (
        "restaurant",
        "dinner",
        "lunch",
        "breakfast",
        "cafe",
        "coffee",
        "pizza",
        "burger",
        "biryani",
        "paneer",
        "beer",
        "food",
        "swiggy",
        "zomato",
        "dhaba",
        "snack",
    ),
    "Travel & Cab": (
        "cab",
        "uber",
        "ola",
        "auto",
        "petrol",
        "diesel",
        "fuel",
        "train",
        "flight",
        "airport",
        "metro",
        "bus",
        "travel",
    ),
    "Rent & Utilities": (
        "rent",
        "electricity",
        "electric",
        "water bill",
        "wifi",
        "broadband",
        "internet",
        "gas bill",
        "maintenance",
        "utility",
    ),
    "Groceries": (
        "grocery",
        "groceries",
        "kirana",
        "vegetable",
        "sabzi",
        "milk",
        "supermarket",
        "bigbasket",
        "dmart",
        "blinkit",
        "zepto",
    ),
    "Entertainment": (
        "movie",
        "cinema",
        "netflix",
        "spotify",
        "concert",
        "game",
        "badminton",
        "cricket",
        "gym",
        "turf",
    ),
    "Shopping": (
        "amazon",
        "flipkart",
        "myntra",
        "shirt",
        "clothes",
        "shoes",
        "mall",
        "shopping",
        "electronics",
    ),
}


def normalize_category(value: str | None) -> str:
    """Return the canonical category name (case-insensitive) or ``Other``."""
    if value is None:
        return "Other"
    cleaned = value.strip()
    if not cleaned:
        return "Other"
    for category in CATEGORIES:
        if category.casefold() == cleaned.casefold():
            return category
    raise ValueError(
        f"unknown category {value!r}; use one of: {', '.join(CATEGORIES)}"
    )


def classify_category(transcript: str, merchant: str | None = None) -> str:
    """Pick a category from keyword matches, deterministically.

    The text with the most keyword hits wins; ties fall back to ``CATEGORIES``
    order so the result is stable.
    """
    haystack = f"{merchant or ''} {transcript}".casefold()
    scores = {
        category: sum(1 for keyword in keywords if keyword in haystack)
        for category, keywords in _KEYWORDS.items()
    }
    best_category = "Other"
    best_score = 0
    for category in CATEGORIES:
        score = scores.get(category, 0)
        if score > best_score:
            best_category = category
            best_score = score
    return best_category
