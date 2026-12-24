# Voice Splitter

Voice Splitter is a full-stack bill-splitting web app (installable as a PWA) that
turns a spoken or typed bill — in Hinglish or English — into an exact,
deterministic split in integer paise.

You can create groups, add members (including registered users via name
suggestions), invite people with a private link, record or type a bill, review
per-item shares, settle up with UPI links and QR codes, mark transfers as paid
(via UPI or externally, fully or partially, with an optional UTR), see your net
balance across every group, and keep a correction/audit history.

## What's inside

| Layer | Technology |
| --- | --- |
| Backend | Python 3.11+, FastAPI, Uvicorn, SQLAlchemy 2.x, Pydantic 2 |
| Database | Supabase PostgreSQL (via `psycopg` v3) with local SQLite fallback |
| Voice transcription | Groq Whisper (`whisper-large-v3`) over HTTP |
| Bill extraction | OpenAI-compatible structured LLM output (Groq / Gemini / OpenAI), with a deterministic offline fallback parser |
| Auth | Server-side email/password sessions, scrypt password hashes, HttpOnly cookie |
| Frontend | React 19, TypeScript, Vite 7, Tailwind CSS 4 |
| PWA | `vite-plugin-pwa` (installable, offline app shell, auto-update) |
| Android | Capacitor shell (`android/`) that loads the deployed PWA |
| Tests | `pytest` (backend), `vitest` (frontend) |

## How the system runs

### 1. Authentication and sessions

- Users sign up with a name, email, and password, then sign in with email and
  password.
- Passwords are stored as salted **scrypt** hashes; plaintext passwords are
  never stored.
- Sessions are opaque 256-bit tokens stored only as SHA-256 digests in the
  `sessions` table and delivered in the `voice_splitter_session` cookie
  (`HttpOnly`, `SameSite=Lax`, `Secure` when served over HTTPS, 30-day TTL).
- All API routes except `/api/health` and the auth routes require a valid
  session cookie.

### 2. Groups and members

- A signed-in user creates a group and becomes its owner (`groups.owner_user_id`).
- While typing a member name, the frontend calls
  `GET /api/member-suggestions?q=...` and shows matching registered users
  (with a masked email hint) and saved contacts from groups you can access.
- Selecting a registered user links that `members.user_id` and creates a
  `group_memberships` row automatically, so the new group appears in their
  account.
- Groups are strictly isolated: only the owner or a joined member can read a
  group, read its audit history, add bills, or edit/delete bills. Non-members
  receive `403`, even if they know the group UUID.
- Any group member can add, change, or clear another member's UPI ID
  (`PATCH /api/groups/{id}/members/{member_id}`), so settlement UPI links stay
  correct. Each change is recorded in the audit history.
- A group invite link uses `/?group=<group-id>`. Any authenticated user with
  that link can idempotently join through `POST /api/groups/{id}/join`.
  Invite links opened before signing in are remembered through signup/login,
  joined automatically, opened, and removed from the URL.
- Spoken aliases (e.g. `TK`, `bhai`) can be added per member; they are used by
  Whisper context and by name resolution, so nicknames split cleanly.
- `GET /api/me/balances` nets the signed-in user's position across every group,
  with pairwise suggestions for registered people linked to several groups.

### 3. Creating a bill and calculating splits

The flow for `POST /api/voice-expense`:

1. The client sends either a transcript JSON body or a multipart audio upload,
   with a required `Idempotency-Key` header.
2. If audio is provided, the backend transcribes it with Groq Whisper.
3. The transcript goes through the configured extractor:
   - LLM extractor (OpenAI-compatible structured output) when configured, or
   - deterministic offline Hinglish/English parser in `backend/voice.py` when
     no key is configured or `VOICE_EXTRACTOR_MODE=mock`.
   - The LLM only extracts intent: payer name, merchant, item names/amounts,
     participants, exclusions, corrections.
4. Backend validation resolves names against group members and converts raw
   rupee amounts to exact integer paise.
5. `backend/splitter.py` performs all arithmetic deterministically:
    - equal or per-item splits with exact exclusions and optional per-item payer
      overrides;
    - exact shares, relative weights, or percentages per item;
    - proportional tax / fee / discount proration across shares;
    - remainder paise distributed with `divmod` and rotated lexicographic order;
    - balances as `paid - owed` (always summing to zero), supporting multiple
      payer contributions per bill;
    - minimum-transfer debt simplification via exact bitmask DP (up to 16
      non-zero balances) with deterministic greedy fallback above that.
6. The expense, item breakdown, shares, audit log, and idempotency record are
   committed atomically. Retrying the same request/key replays the stored
   result; reusing a key for a different payload returns `409`.
7. The response includes balances, settlements, and UPI payment links
   (`upi://pay?...`) for members with a UPI ID.
8. Expenses are auto-categorized (`Food & Dining`, `Travel & Cab`,
   `Rent & Utilities`, `Groceries`, `Entertainment`, `Shopping`, `Other`) by the
   LLM extractor or deterministic keywords, and the group state includes a
   category spend breakdown.

When the bill cannot be split, the API returns the transcript, the parsed bill,
and ready-made **clarification questions** (each option is a complete corrected
bill computed server-side). The app pops a dialog where the user can tap an
option, type an answer, or speak it (`POST /api/transcribe`); the answer is sent
to `POST /api/groups/{id}/clarify`, which re-interprets the bill. The chosen
patch is saved with `POST /api/groups/{id}/expenses` (idempotent). The frontend
never computes money amounts.

### 4. Editing, deleting, and audit history

- Only the logged-in user who created an expense may edit or delete it. Expenses
  created before authentication existed (`created_by_user_id IS NULL`) remain
  non-modifiable.
- Editing creates a new corrected version and supersedes the previous active
  version; deleting is a soft delete (`deleted_at`). Active balances recalculate
  without destroying history.
- Every write is recorded in `audit_logs` and shown in the frontend History
  drawer.

### 5. Settling up and completed payments

- The group state (`GET /api/groups/{id}`) returns member balances, simplified
  settlements, and the completed-payment history.
- After paying a suggested transfer — through the in-app **Pay via UPI** link or
  by any other method (cash, bank transfer, another UPI app) — the user marks it
  paid via `POST /api/groups/{id}/payments` with `method` set to `upi` or
  `external`.
- A recorded payment is applied to the members' remaining balances: the payer's
  balance increases by the amount paid and the recipient's decreases. Balances
  still sum to zero, and `simplify_debts` recomputes the remaining transfers so
  fewer/different payments may be needed.
- Amounts are validated in integer paise against the payer's outstanding debt
  and the recipient's outstanding credit; overpayments, wrong-direction
  transfers, and settled members are rejected (`409`).
- Payments are per group: recording one in one group never changes another
  group's balances or history.
- The group owner or the person who recorded a payment can undo it
  (`DELETE /api/groups/{id}/payments/{payment_id}`); both actions are written to
  `audit_logs`.
- Settlements can be partial (`0 < amount <= suggested`), optionally with a
  12-digit UTR/UPI reference and a note; both are persisted and audited, and the
  remaining transfers are re-simplified.
- The mark-paid dialog shows an instant UPI QR code for the exact amount next
  to the mobile `upi://` deep link.
- **Share balances** uses the native share sheet (`navigator.share`) with
  clipboard and `wa.me` fallbacks, including the group invite URL.
- The open group is polled with `If-None-Match`/`ETag`, so other members' new
  expenses, edits, and completed payments appear automatically (`304` when
  nothing changed).
- **Download CSV statement** exports the full ledger (expense versions,
  active shares, completed settlements, audit entries) with formula-injection
  escaping.

### 6. Frontend experience

- Auth screen with login/signup and invite-link continuation.
- Group setup with member-name suggestions and UPI entry.
- Group switcher, invite-link copy, voice recorder/transcript input, latest
  split card, expense list with edit/delete controls, balances/settlements with
  a "Mark as paid" dialog for both UPI and external payments, completed-payment
  history with undo, and audit drawer.
- On session expiry (`401`) the UI returns to the sign-in screen. On a stale
  `403`/`404` group it removes the inaccessible group from local storage.
- PWA service worker precaches the built app shell and updates automatically.

## Project structure

```text
voice-splitter/
├── backend/
│   ├── auth.py              # scrypt hashing, session issuance/resolution
│   ├── config.py            # env loading from env/.env.backend
│   ├── database.py          # engine, session factory, additive migrations
│   ├── expense_service.py   # groups, suggestions, splits persistence, balances, audit
│   ├── main.py              # FastAPI app and HTTP endpoints
│   ├── models.py            # SQLAlchemy models (10 tables)
│   ├── schemas.py           # strict Pydantic request/response schemas
│   ├── splitter.py          # deterministic integer-paise split calculator
│   ├── voice.py             # Whisper transcription + LLM/offline extraction
│   └── tests/               # pytest unit and API integration tests
├── frontend/
│   ├── src/
│   │   ├── api/             # fetch client, voice submission, API tests
│   │   ├── components/      # auth, setup, voice, expenses, balances, audit, dialogs
│   │   ├── hooks/           # audio recorder and voice submission state
│   │   ├── lib/             # formatting, money, invite URLs, storage, summary
│   │   └── App.tsx          # main app state and routing between views
│   ├── vite.config.ts       # React, Tailwind, PWA, dev proxy to backend
│   └── package.json
├── package.json             # Capacitor CLI + Android platform dependencies
├── package-lock.json
├── capacitor.config.json    # Capacitor config; server.url points at the deployed PWA
├── android/                 # native Android project (Gradle wrapper included)
├── env/
│   ├── .env.backend.example # committed template (no secrets)
│   └── .env.frontend.example
├── AGENTS.md                # repository engineering rules
├── pyproject.toml
└── README.md
```

## Android app

The repository contains a Capacitor shell that wraps the hosted PWA in a native Android app:

- Root `package.json`, `package-lock.json`, and `capacitor.config.json` install the Capacitor CLI, core, and Android platform packages.
- `capacitor.config.json` sets `server.url` to the deployed PWA (`https://voice-splitter-production.up.railway.app`). The backend serves the built frontend on the same origin, so the app loads the live frontend and API from there.
- `android/` is the generated native Android project (Gradle wrapper included).
- `android/app/src/main/assets/capacitor.config.json` is committed so the native app knows the remote server URL.

Build the debug APK (requires the Android SDK on `PATH` or an `sdk.dir` in `android/local.properties`):

```bash
cd android
./gradlew assembleDebug
```

The APK is written to `android/app/build/outputs/apk/debug/app-debug.apk`.

To open the project in Android Studio instead: `npx cap open android`.

## API overview

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/health` | Health check (no auth) |
| `POST` | `/api/auth/signup` | Create account, set session cookie |
| `POST` | `/api/auth/login` | Sign in, set session cookie |
| `POST` | `/api/auth/logout` | Revoke session and clear cookie |
| `GET` | `/api/auth/me` | Current signed-in user |
| `GET` | `/api/member-suggestions?q=` | Registered-user/contact name suggestions |
| `GET` | `/api/me/balances` | Net position across all of your groups |
| `GET` | `/api/groups` | Groups owned by or joined by the current user |
| `POST` | `/api/groups` | Create a group and its members |
| `POST` | `/api/groups/{group_id}/join` | Idempotently join via invite link |
| `PATCH` | `/api/groups/{group_id}/members/{member_id}` | Add/edit/clear a member's UPI ID |
| `POST` | `/api/groups/{group_id}/members/{member_id}/aliases` | Add a spoken alias |
| `DELETE` | `/api/groups/{group_id}/members/{member_id}/aliases/{alias}` | Remove a spoken alias |
| `GET` | `/api/groups/{group_id}` | Group state: members, balances, settlements, payments, expenses (ETag) |
| `GET` | `/api/groups/{group_id}/audit` | Expense/audit history |
| `GET` | `/api/groups/{group_id}/export.csv` | Full ledger CSV download |
| `POST` | `/api/voice-expense` | Transcribe/extract/split/persist a bill |
| `POST` | `/api/transcribe` | Audio-only transcription for spoken clarification answers |
| `POST` | `/api/groups/{group_id}/expenses` | Save a clarification patch as a new expense (idempotent) |
| `POST` | `/api/groups/{group_id}/clarify` | Re-interpret the bill with a clarification answer |
| `PATCH` | `/api/groups/{group_id}/expenses/{expense_id}` | Creator-only edit/correction |
| `DELETE` | `/api/groups/{group_id}/expenses/{expense_id}` | Creator-only soft delete |
| `POST` | `/api/groups/{group_id}/payments` | Mark a settlement paid (UPI or external) and re-simplify |
| `DELETE` | `/api/groups/{group_id}/payments/{payment_id}` | Owner/recorder-only undo of a completed payment |

FastAPI also exposes interactive docs at `/docs` while the backend is running.

Common status codes: `401` not signed in, `403` not a group member or not the
expense creator, `404` group/expense not found, `409` conflict/idempotency
mismatch, `422` validation error, `502`/`503` voice provider or configuration
error.

## Database tables

The backend auto-creates tables and applies additive migrations on startup
(`init_db`):

- `users` — account, display name, password hash
- `sessions` — hashed session tokens and expiry
- `groups` — group name and owner
- `group_memberships` — users joined via invite or linked on creation
- `members` — bill-participant names/UPI IDs inside a group, optionally linked to a user
- `expenses` — active/corrected/deleted bill versions and metadata
- `expense_items` — per-item amounts, payers, participants, exclusions, shares
- `expense_payers` — each member's paid contribution (multi-payer bills)
- `idempotency_keys` — stored response per request key
- `settlement_payments` — completed transfers (payer, recipient, integer paise, UPI/external, recorder)
- `audit_logs` — immutable create/edit/delete/payment snapshots

For Supabase PostgreSQL, `DATABASE_URL` is normalized to the
`postgresql+psycopg` driver automatically. Keep the database private and do not
expose the connection string to the frontend.

## Environment configuration

Secrets live in `env/` and are gitignored:

- `env/.env.backend` — copied from `env/.env.backend.example`
- `env/.env.frontend` — copied from `env/.env.frontend.example`

Only `*.example` templates are committed. Never commit real keys or database
credentials.

### Backend variables (`env/.env.backend`)

| Variable | Purpose |
| --- | --- |
| `DATABASE_URL` | Supabase PostgreSQL pooler URL (recommended) or SQLite fallback, e.g. `sqlite:///./voice_splitter.db` |
| `GROQ_API_KEY` | Groq API key for Whisper audio transcription |
| `GROQ_WHISPER_MODEL` | Whisper model name (default `whisper-large-v3`) |
| `WHISPER_LANGUAGE` | Optional ISO language hint (e.g. `hi`); unset auto-detects, which usually handles Hinglish best |
| `GROQ_BASE_URL` | Optional Groq-compatible base URL |
| `VOICE_EXTRACTOR_MODE` | `auto` (default), `llm`, or `mock` (deterministic offline parser) |
| `EXTRACTOR_API_KEY` | API key for the OpenAI-compatible extractor (or use `GEMINI_API_KEY` / `OPENAI_API_KEY`) |
| `EXTRACTOR_BASE_URL` | Extractor base URL, e.g. `https://api.groq.com/openai/v1` |
| `EXTRACTOR_MODEL` | Extractor model name, e.g. `openai/gpt-oss-120b` |

With no extractor key in `auto` mode, the app still works using the offline
deterministic parser. Audio transcription needs `GROQ_API_KEY`. Set
`VOICE_EXTRACTOR_MODE=mock` to force offline parsing in tests or demos.

### Frontend variables (`env/.env.frontend`)

Vite reads env files from `env/` (`envDir: "../env"`). In development the
frontend calls same-origin `/api` routes, and `vite.config.ts` proxies `/api`
to `http://127.0.0.1:8000`. For production, serve the built frontend and reverse
proxy `/api` to the FastAPI backend on the same origin.

## Running locally

### 1. Backend

From the repository root:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements-dev.txt

cp env/.env.backend.example env/.env.backend
# Edit env/.env.backend with your database/API keys, or leave DATABASE_URL as SQLite

uvicorn backend.main:app --reload --port 8000
```

- Default local database: SQLite at `voice_splitter.db` (gitignored).
- With Supabase, set `DATABASE_URL` to the Postgres pooler URL ending in
  `?sslmode=require`.
- On startup, `init_db` creates missing tables and adds missing additive
  columns to existing databases.

### 2. Frontend

In a second terminal:

```bash
cd frontend
npm ci
cp ../env/.env.frontend.example ../env/.env.frontend
npm run dev
```

Open `http://localhost:5173`. The dev server proxies `/api` to port `8000`.

Production build/preview:

```bash
cd frontend
npm run build
npm run preview
```

## Running tests

Backend (from repository root):

```bash
python3 -m pytest backend/tests -q
```

Frontend:

```bash
cd frontend
npm run build   # TypeScript check + Vite production build
npm test        # Vitest unit tests
```

The backend tests use an isolated SQLite database per test and the offline
`mock` extractor; no network or API keys are required.

## Engineering rules

- **Money is always integer paise.** No floats or `Decimal` for currency;
  boundary schemas use strict integers and reject booleans/floats.
- **LLMs never do arithmetic.** They only extract structured intent. All totals,
  shares, remainders, balances, and settlements live in deterministic backend
  code (`backend/splitter.py`).
- **The frontend only displays backend math.** It formats paise for display and
  never recomputes splits.
- **Ownership and isolation are enforced server-side.** Membership checks happen
  before group reads/writes, and expense edits/deletes additionally require the
  original creator.
- **Secrets stay out of git.** `env/.env*` is ignored except `*.example`.
- **Determinism matters.** Split functions are pure, have no randomness or
  clock dependence, and are covered by exact reconciliation tests.
