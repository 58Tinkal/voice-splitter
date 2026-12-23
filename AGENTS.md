# AGENTS.md — Voice Splitter

Non-negotiable rules for every human or AI agent working in this repository.
Read this file before making any change.

## 1. Money is strictly integer paise

- Every monetary value is stored, transmitted, and calculated as an integer
  number of paise (1 INR = 100 paise). `₹1.50` is `150`, never `1.5`.
- NEVER use floats, `Decimal`, or any binary floating-point type for currency
  anywhere: Python, JavaScript/TypeScript, SQLite, JSON, prompts, or tests.
- SQLite money columns MUST use `INTEGER` affinity. Python boundaries MUST
  reject `float` and `bool` amounts (`bool` is an `int` subclass). FastAPI /
  Pydantic schemas MUST type every money field as `int`.
- Rupee input is converted to paise exactly once, deterministically (integer
  or string parsing), at the input boundary. Never round or drop paise.
- Never use floor division alone for splits. Use `divmod(amount_paise, n)` and
  the engine's remainder distribution so allocated shares always sum exactly
  to the source amount.

## 2. LLMs never perform arithmetic

- LLMs (voice/transcript parsing, chat, extraction) may only extract structured
  intent: item names, participant names, exclusions, payer names, and raw
  amounts. LLMs MUST NOT compute totals, shares, remainders, balances, taxes,
  discounts, or settlements.
- ALL split calculations and minimum-transaction debt simplification MUST live
  in deterministic backend code, with `backend/splitter.py` as the single
  source of truth.
- The frontend only displays backend results; it MUST NOT re-implement or
  adjust split math.
- Every change touching money MUST be covered by deterministic tests.

## 3. Fixed stack

- Backend: Python + FastAPI + SQLite (SQLAlchemy 2.x), under `backend/`.
- Frontend: React + Vite + Tailwind CSS, installable as a PWA, under
  `frontend/`.
- Do not add alternative frameworks, ORMs, or currency libraries without
  explicit approval.

## 4. Engine contract (`backend/splitter.py`)

- Public API: `split_equal`, `split_bill`, `simplify_debts`, `Item`,
  `Transfer`, `ItemSplit`, `BillSplit`.
- Supports equal splits, exact per-item exclusions (plus optional explicit
  item participant subsets), per-item payer overrides (`payer_override`), and
  a payer may be excluded from consuming the item they paid for.
- Remainder paise: split with `divmod`; leftover paise go one each to eligible
  participants in lexicographic order, starting at the item's rotation offset.
  Items rotate by their position in the bill so leftovers spread fairly across
  items while remaining fully deterministic.
- Balance sign convention: `balance = paid - owed`. Positive means the
  participant must receive money (creditor); negative means they must pay
  (debtor). Balances must always sum to zero.
- `simplify_debts` minimises the number of transfers: exact bitmask DP for up
  to 16 non-zero balances, deterministic largest-debtor/largest-creditor
  greedy fallback (at most `n - 1` transfers) above that. Tie-breaking is
  lexicographic and output ordering is stable.
- All functions are pure. Never add randomness, wall-clock dependence, or
  locale-dependent ordering.

## 5. Testing gates

- From the repository root run: `python3 -m pytest backend/tests -q`.
  All tests must pass. Never claim tests passed without running them.
- Every bug fix or new split rule needs a regression test. Keep the tricky
  edge cases green: paise remainders, rotated remainders, exact item
  exclusions, payer overrides (including an excluded payer), 1-paise and zero
  amounts, cycle cancellation, optimal minimum transactions, and amounts
  beyond float precision.
- Valid test inputs use integer paise only; floats appear solely as
  deliberately invalid inputs in boundary-rejection tests. Tests assert exact
  reconciliation: `sum(shares) == amount_paise`, `sum(balances) == 0`, and
  every balance is settled to zero after applying settlements.

## 6. Engineering workflow

- Inspect existing code before editing; keep changes small and scoped.
- Preserve deterministic behaviour and backwards compatibility of API shapes.
- Never commit secrets or `.env` files.
- Report what changed, why, files touched, commands run, and remaining risks.
