# Family Hub — Implementation Plan

Sources of truth: `CLAUDE.md`, `SPEC.md`. This plan records the review findings, the
architecture, and the decisions taken where the spec leaves details open.

## 1. Review of supplied files

| File | Finding | Action |
|---|---|---|
| `compose.yaml` | No frontend healthcheck; backend/db have one. | Add an nginx healthcheck (busybox `wget`). |
| `compose.yaml` | Backend `TZ` set, app timezone not configurable. | Backend reads `APP_TIMEZONE` (default `Asia/Taipei`). |
| `Dockerfile.backend` | Runs `alembic upgrade head` before uvicorn — non-destructive, idempotent. | Keep as is. |
| `Dockerfile.frontend` | Context is `./frontend`, copies `nginx.conf` from the context. | Keep; add `frontend/.dockerignore`. |
| `frontend/nginx.conf` | Fine for SPA + `/api` proxy. Missing basic security headers, gzip. | Add headers (`X-Content-Type-Options`, `Referrer-Policy`, `X-Frame-Options`), long cache for hashed assets. |
| `.env.example` | `APP_ORIGIN` single value. | Allow a comma-separated list (CSRF origin allow-list). Documented. |
| — | No `.dockerignore`, no source, no tests. | Create everything listed below. |
| — | No way to run backend tests against a separate DB. | Add `compose.test.yaml` (ephemeral tmpfs Postgres, never touches the production volume). |
| SPEC | Admins need to see active invitations to revoke them, but no list endpoint. | Add `GET /api/families/{fid}/invitations` (admin only). |
| SPEC | Family Home module summaries need data. | `GET /api/families/{fid}/modules` returns `enabled` + a permission-aware `summary`. |

## 2. Architecture (modular monolith)

```
backend/app
  core/        config, db engine/session, security (argon2id, HMAC token hashing), clock, errors
  models/      SQLAlchemy 2 models: user, family, note, bank
  schemas/     Pydantic request/response models (strict money/rate strings)
  repositories/ small query helpers (membership lookups, ledgers)
  services/    business rules + authorization (auth, family, notes, recurrence, bank)
  api/         FastAPI routers (thin), deps (current user, CSRF)
  modules/     module registry (notes, bank) — new modules register here
  main.py      app factory
backend/alembic  migrations
backend/tests    pytest (unit + API integration against real PostgreSQL)

frontend/src
  components/ui shadcn-style primitives (Radix Dialog/Popover/Tooltip/Dropdown)
  components/   shared AppHeader, CardGrid, Avatar, ConfirmDialog, states
  features/auth|family|notes|bank   pages, hooks, dialogs per feature
  modules/registry.tsx   frontend module registry (icon, colour, route, summary renderer)
  services/api.ts        fetch wrapper (cookies, CSRF header, error mapping)
  utils/ money (BigInt cents), dates (Asia/Taipei), recurrence display
```

Notes and Bank never import each other. Both depend only on `core`, family membership
(`services/family.require_member`) and the module registry (`require_module_enabled`).

## 3. Decisions on unspecified details

- **Sessions**: 32-byte random token in `fh_session` cookie (HttpOnly, SameSite=Lax,
  Secure per `COOKIE_SECURE`); DB stores `HMAC-SHA256(SESSION_SECRET, token)`. TTL 14 days
  (`SESSION_TTL_HOURS`).
- **CSRF**: double-submit token. `GET /api/auth/csrf` sets the readable `fh_csrf` cookie; every
  POST/PATCH/DELETE must send `X-CSRF-Token` equal to it. If `Origin` (or `Referer`) is present it
  must be in `APP_ORIGIN`; `Sec-Fetch-Site: cross-site` is rejected.
- **Login rate limiting**: in-process sliding window, 10 failures / 15 min per username and
  50 per client IP (IP from nginx `X-Real-IP`; the backend is not reachable except through nginx).
  Single uvicorn worker, so in-memory is consistent. Returns 429.
- **Username**: NFKC + lowercase, 3–32 chars of `a-z 0-9 . _ -`. Password 8–128 chars.
- **422 responses** strip the echoed `input` so passwords never appear in error bodies.
- **Notes "task type" filter** = periodic vs. one-time.
- **Interest rate** stored as percent (`5.0000` = 5 %), 0–100. Rate entries cannot be future-dated
  or earlier than the account opening date. A `sequence` identity column gives deterministic ordering.
- **Transactions**: `amount` must be a JSON string `^\d+(\.\d{1,2})?$`, > 0, ≤ 9 999 999 999 999 999.99.
  `idempotency_key` is required; a retry with the same key and same payload returns the original
  (200), a different payload with the same key returns 409.
- **Reversal**: only non-reversal entries, once (unique `reversal_of`), reason required (stored as memo).
- **Family removal/leave** blocked (409 with explanation) for: last admin, the banker, a bound depositor
  with an account, a note owner. There is no promote-admin endpoint in the MVP, so the creator remains admin.
- **Modules**: rows created on family creation; a missing row means the registry default. Disabling
  returns 403 `module_disabled` from that module's API; data is untouched.
- **Growth chart**: account detail returns `balance_series` (end-of-day balance after each ledger date,
  last 60 dates) derived from the real ledger; rendered as a small SVG line.
- **Frontend money**: decimal strings parsed to `BigInt` cents; no floating point.

## 4. Steps

1. Backend scaffold: config, DB, models, Alembic migration, `/api/health`.
2. Auth + sessions + CSRF + rate limit; family, membership, invitations, modules.
3. Notes + recurrence engine (pure functions, unit-tested).
4. Bank ledger with row locks, idempotency, reversal, rates, binding.
5. Backend tests (unit + API + concurrency + migration/metadata consistency) via `compose.test.yaml`.
6. Frontend: routing, API client, pages, dialogs, cards, filters; Vitest tests; `npm run build`.
7. Docker: build and run on the test host, smoke test via curl, Playwright E2E (two users,
   desktop + mobile viewport screenshots), restart/recreate persistence check.
8. README (setup, backup, restore, upgrade, HTTPS, troubleshooting) and IMPLEMENTATION_STATUS.md.

---

# Enhancement release (Family_Hub_Enhancement_SPEC_v0.5)

Sources: `../../Family_Hub_Enhancement_SPEC_v0.5.md` (kept unchanged as a reference) and the
enhancement implementation instructions. The original `SPEC.md` stays the baseline. The enhancement
spec overrides only the functionality it explicitly changes.

## 5. Starting point (inspected before any change)

- Working tree: the whole `family-hub-instructions` directory is untracked in the parent Git repo
  (nothing committed). There were no other uncommitted changes inside the project.
- Baseline on the test host before changes: backend **84 passed**, frontend **39 passed**, build OK.
- Development copy on the test host: `/root/familyhub-v2`. The deployed stack in `/root/familyhub`
  (port 8080) was not modified, rebuilt or restarted.

## 6. Phase plan and decisions

| Phase | Scope | Key decisions |
|---|---|---|
| 1 UI/RWD | Palette, card sizes, RWD, bank list on mobile | One palette file, `frontend/src/theme/colors.ts`, plus `bg-canvas` in Tailwind (a unit test checks they match). Note cards have a fixed height (`h-56`). Family, module and account cards are `h-40`. Module cards use saturated tints. Page background is `#F0EDE6`. |
| 2 Text limits | Title 40 / content 200 weighted units | ASCII = 1, any other code point = 2, counted after NFC normalisation and whitespace stripping (same as the server). Inputs have **no `maxLength`**, so IME composition and paste are never cut. While an IME is composing, the counter keeps its last committed value. The edit dialog sends only changed fields, so an old oversized note can get a new title without touching its content. The DB check constraints are **not** tightened (existing rows stay valid). The limits are enforced in the API schemas. |
| 3 Registration | Canvas game + email verification only | See §7. |
| 4 AI foundation | Provider interface, mock, flags, quotas, budget | Backend only. No endpoint, no UI, no external call, no API key. See §8. |
| 5 Location | Family Location module | See §9. |
| 6 LLM smart notes | Deferred | Only the parse request/result schemas exist, and nothing uses them yet. |

## 7. Registration security design

- **Config**: `backend/config/registration.yaml`, with the exact content from the instructions. The
  path can be overridden with `REGISTRATION_CONFIG`. A strict Pydantic model validates it at startup.
  The backend refuses to start (fails closed) on any of:
  - an unknown key
  - an unknown module or game ID
  - a duplicate entry
  - an empty game list
  - an enabled module whose section is missing
  - a `selection_mode` other than `random`
- **Flow API** (every POST needs CSRF):
  - `GET /api/auth/registration/config`
  - `POST /api/auth/registration/start`
  - `POST /api/auth/challenges`
  - `POST /api/auth/challenges/{id}/verify`
  - `POST /api/auth/email/send` (`/email/resend` is an alias)
  - `POST /api/auth/email/verify`
  - `POST /api/auth/register` with `{flow_token, grants}`

  The old one-step `POST /api/auth/register {username,password,display_name}` still works, but
  **only** when `security_modules` is empty.
- **Start** validates the username, the password and uniqueness. These checks cannot be disabled.
  It stores the Argon2id hash in a pending `registration_flows` row (valid 30 min) and returns a
  random flow token. The DB keeps only the token's HMAC.
- **Games**: the server generates the parameters and replays the client's raw taps `(t, x, y)` on a
  fixed 320×320 logical board. It checks:
  - the timeline is monotonic, with at least 50 ms between taps and at least 1.5 s in total
  - the timeline is not longer than the time since the challenge was issued, plus 1.5 s
  - coordinates are on the board, and there are at most 200 events
  - per-game miss and error caps, and each target is counted once
  - moving targets get a latency tolerance of 0–150 ms

  A challenge expires after `challenge_expiry` seconds, allows `max_attempts` verifications and is
  bound to its flow. It is locked `FOR UPDATE` and consumed on success. A flow can request at most 10
  challenges. Passing issues a single-use `canvas_game` grant, valid 15 min.
- **TypeScript mirror**: `frontend/src/features/registration/games/logic.ts` mirrors the Python
  validators. A shared fixture generated by the server validator
  (`backend/tests/fixtures/games.json`, copied to `frontend/.../__fixtures__/games.json`) is asserted
  on both sides. A Monte Carlo test (400 random-tapping runs per game) asserts at most 12 passes (3 %).
- **Accessibility**: the static games (number sequence, shape matching, odd one out) put a focusable,
  labelled button over every target, for keyboard and screen-reader use. The moving games offer
  「改用可用鍵盤操作的遊戲」, which asks the server for a static game (`accessible: true`). Shapes always
  differ by outline, so colour is only a redundant cue.
- **Email**:
  - A code can only be sent after a valid game grant, when that module is on.
  - The code is 6 digits from `secrets`, stored as an HMAC bound to the flow and the address, and
    valid for `expiry_seconds`.
  - 5 wrong attempts invalidate the code. Every send invalidates earlier codes.
  - Resends have a 30 s cooldown, and a flow can send at most 5 emails.
  - A correct code issues a single-use `email_verification` grant, valid 10 min.
- **Enumeration**: email addresses are **not unique**. Decision: parents can register children with
  their own address. The send response is identical for any address. Usernames keep the original
  behaviour (409 when taken, as in the MVP).
- **Account creation**: `POST /register` locks the flow row and consumes every required grant
  atomically. It then creates the user (email + `email_verified_at`) and clears the password hash
  stored in the flow. Only then is the session issued. Under concurrent completions, exactly one
  succeeds.
- **Delivery**: `EMAIL_BACKEND` is `smtp` (env SMTP settings), `file` (E2E only), `memory` (unit tests)
  or empty. **Decision:** when email verification is enabled but no delivery is configured, the
  backend still starts but refuses registration with a clear message (`email_unavailable`). A fresh
  `docker compose up` therefore works, and no account can skip verification.
- **Cleanup**: expired flows, with their challenges, codes and grants, are deleted whenever a new
  flow starts.
- **Not implemented and not reserved**, as instructed: IP/global rate limit, disposable-email block,
  Turnstile, invite codes, SMS, OAuth.

## 8. AI foundation design

- **Code** (`app/ai/`):
  - `provider.py`: the `LLMProvider` protocol and `MockLLMProvider`
  - `config.py`: `AI_*` environment settings
  - `schemas.py`: the future parse request and result, reusing the note rules
  - `gateway.py`: reservation, settlement and retries
  - `cli.py`: operator commands for status, kill switch and entitlements
- **Tables**:
  - `system_feature_flags`: the runtime kill switch
  - `ai_entitlements`: explicit per-user access
  - `ai_budget_windows`: day and month budgets, NUMERIC(14,4) TWD
  - `ai_requests`: one row per attempt. Prompt and output text are never stored.
- **Reservation** runs in one transaction with both budget rows locked `FOR UPDATE`. It checks the
  flags, the entitlement, the per-minute limit, the per-user and per-family daily limits and the
  global concurrency. For both day and month it requires `spent + reserved + max_cost ≤ limit`.
  `max_cost` is (max input + max output tokens) × price, rounded **up** to 0.0001.
- **Settlement** runs in a second transaction:
  - success → the actual cost is booked
  - timeout or missing usage → the reservation is kept (`unknown_usage`) until `reconcile()`
  - error → the reservation is released only when the provider says it was not billed
- **Retries** (at most `AI_MAX_RETRIES`) re-reserve and count toward the limits.
- **Idempotency**: one key per user. A succeeded key never reaches the provider again. Concurrent
  duplicates hit a unique constraint and get `ai_in_progress`.
- **Defaults**: AI is off (`AI_ENABLED=false`) and prices are unset, so every call is refused even if
  the flag is turned on by mistake.

## 9. Family Location design

- **Module and UI**: module `location` (「家庭位置」) in both registries, a card on Family Home, and
  the page `/families/:id/location`.
- **Tables**: `family_location_shares` and `family_member_locations`. Both have a composite FK to
  `family_members` with **ON DELETE CASCADE**, so leaving, removal or family deletion removes the data.
- **API**:
  - `GET /families/{fid}/locations`
  - `PUT /families/{fid}/location/sharing {enabled}`
  - `PUT /families/{fid}/location/me {latitude, longitude, accuracy, captured_at}`

  No user ID is ever accepted from the client.
- **Server rules**:
  - Turning sharing off deletes the position in the same transaction.
  - Report and revoke lock the same share row.
  - A report whose capture time is older than or equal to the stored one → 409.
  - A capture time more than 2 min in the future, or older than 10 min → 422.
  - More than one report per 10 s → 429.
- **Browser** (`LocationReporter`):
  - uses watchPosition plus an interval timer, and refreshes when the page becomes visible again
  - uploads after 50 m of movement or 60 s
  - uses the device timestamp as the capture time and ignores cached fixes
  - runs one upload at a time, with exponential back-off

  It runs only for the family in the current URL, and only while sharing is on. Leaving that
  family's pages, logging out or turning sharing off stops it.
- **Map**: Leaflet 1.9.4 with vector markers (no image assets) and a configurable tile provider
  (default OpenStreetMap, attribution always shown). The CSP `img-src` now allows `https:` for tiles.
  The server sends `Permissions-Policy: geolocation=(self)`.
- **Parameters** (`LOCATION_*`):

  | Parameter | Default |
  |---|---|
  | Update interval | 60 s |
  | Movement threshold | 50 m |
  | Stale after | 300 s |
  | Map poll | 45 s |
  | Minimum report spacing | 10 s |
  | Max capture age | 600 s |
  | Tile URL and attribution | OpenStreetMap |

---

# Enhancement v0.6 (Family_Hub_Enhancement_SPEC_v0.6.md)

Scope: Family Bank (opening date, request workflows, monthly interest) and a shared Notification
Center over WebSocket. The v0.6 spec is kept unchanged as a reference
(`../../Family_Hub_Enhancement_SPEC_v0.6.md`).

## 10. Starting point

- Working tree: the project directory is still untracked in the parent Git repo. There were no other
  uncommitted changes inside it.
- Baseline before v0.6 (executed 2026-11-27): backend 254 passed, frontend 110 passed, E2E 7 passed.
- Backend worker configuration: `Dockerfile.backend` runs **one** uvicorn process (no `--workers`), so
  an in-memory WebSocket connection manager is valid. Several workers would need cross-process event
  distribution (e.g. PostgreSQL `LISTEN/NOTIFY`). That is not implemented.
- Deployed data (read-only inspection of the running deployment): 1 bank, 1 account (bound to a
  member), 1 deposit booked directly, no interest entries, 1 rate record. Nothing was changed there.

## 11. Business decisions (asked and approved by the project owner on 2026-11-27)

All four proposals were approved as recommended:

| # | Topic | Approved rule |
|---|---|---|
| 1, 9 | Interest calculation and scheduler | Asia/Taipei end-of-day ledger balance × rate valid that day ÷ days in that year (365/366). Sum the month, round **half-up once** to 0.01. Rates are not retroactive. In-process scheduler (no extra container) runs on the 1st at/after 00:05. After downtime, missed months are settled oldest first. The posting date is always the 1st of the next month. Zero interest creates no entry but records the settlement. |
| 2, 3 | Reservation, cancel, reject, disputes, reversal | A withdrawal reserves its amount at submission (available = balance − reserved). Before the banker confirms: the depositor may cancel and the banker may reject (reason required); both release the reservation. After delivery: no cancel or reject; disputes are handled outside the app in this release. Reversal stays banker-only on completed ledger entries. |
| 4, 5 | Migration, first month, manual interest, backdating | No historical recalculation. The first automatic month is the first full month after activation (`BANK_INTEREST_FIRST_MONTH`). Automatic settlement is **off by default**. While it is on, manual interest is refused (existing manual entries are kept) and settled months cannot be booked into. |
| 6, 7, 10 | Unbound accounts, banker as depositor, initial balance | Bound accounts move money only through requests (no direct banker entries). Unbound accounts are recorded directly by the banker, labelled 「Banker 代記」. A banker who is also the depositor performs both roles step by step (nothing is skipped). New accounts start at 0, as before. |
| 8 | Notification retention | **Not decided.** Notifications are never deleted automatically. |

Derived decisions (not asked, documented):
- **Reversal date in a settled month**: reversing an entry dated in a settled month is booked **today**,
  so settled months stay closed. Otherwise it keeps the original date, as in the MVP.
- **Reversal and reservations**: a reversal may not leave the balance below the open withdrawal
  reservations.
- **Rate changes**: the effective date can only be today. History is kept, and the bound depositor is
  notified.
- **Ledger effective date**: request completion books the entry with the completion day (Asia/Taipei),
  so pending time earns no interest.
- **Ledger actor**: the banker for deposits, the depositor for withdrawals.
- **Idempotency**: the ledger key is `request-<id>`.
- **Settlement entries**: actor = banker, key = `interest-YYYY-MM`, memo 「YYYY 年 M 月利息（自動結算）」.

## 12. Design

**State machine** (`backend/app/services/bank_requests.py`, `bank_transaction_requests` table):

```text
deposit:    pending_banker_confirmation --banker: money received--> completed (+ ledger deposit)
withdrawal: pending_banker_confirmation --banker: money delivered--> pending_depositor_confirmation
            pending_depositor_confirmation --depositor: money received--> completed (+ ledger withdrawal)
both:       pending_banker_confirmation --depositor cancels--> cancelled
            pending_banker_confirmation --banker rejects (reason)--> rejected
```

- Each transition locks the account row, then the request row.
- Repeating a transition that already happened returns the current state (no second effect).
  Anything else returns 409 `invalid_transition`.
- DB constraints:
  - completed ⇔ `ledger_transaction_id` is set
  - unique `ledger_transaction_id`
  - unique (account, idempotency key)
  - a deposit never has a depositor step
- Requests and ledger entries are separate records. The client only names an action; it never sends
  a state or a balance.

**Interest** (`backend/app/services/bank_interest.py`, `bank_interest_settlements` table):

- The calculation is a pure function, unit-tested.
- `settle_due()` handles each account-month in its own transaction:
  - takes an account row lock
  - checks the unique (account, month) settlement
  - uses a unique ledger key
- It is safe to run concurrently and repeatedly. A failure stops that account (so a later month is
  never settled before an earlier one) and is retried on the next tick.
- Configuration: `BANK_INTEREST_AUTO_ENABLED` (false), `BANK_INTEREST_FIRST_MONTH` (YYYY-MM, required
  when enabled), `BANK_INTEREST_RUN_AFTER` (00:05), `BANK_INTEREST_CHECK_SECONDS` (300). An invalid
  config stops the backend at startup.

**Notifications** (`backend/app/services/notifications.py`, `notifications` table):

- Shared and module-agnostic (`module`, `event_type`, `resource_type/id`, `link`).
- `notify()` writes the row in the business transaction.
- Real-time hints are queued on the SQLAlchemy session and published in an `after_commit` hook.
  Rollback means no row and nothing published. A delivery failure cannot affect committed data.
- At delivery time, family events are filtered by current membership.
- The API shows a user only their own notifications, and only for families they still belong to.

**WebSocket** (`GET /api/ws`, `backend/app/api/realtime.py`, `backend/app/core/realtime.py`):

- Authentication: the existing HttpOnly session cookie (no token in the URL) plus an Origin check
  against `APP_ORIGIN`. A failed check is refused before accept.
- The session is re-validated every 60 s. Logout closes that session's sockets (code 4401).
- Server ping every 25 s.
- Events are hints only: `hello{unread}`, `notification`, `notifications_changed`, `bank_changed`,
  `ping`, `session_ended`.
- nginx: a dedicated `location = /api/ws` with Upgrade/Connection headers and a 120 s read timeout.

**Frontend:**

- One `RealtimeProvider` per tab inside the authenticated layout (closed on logout/unmount).
- Exponential backoff with jitter (1 s to 30 s), plus a watchdog for silent connections.
- Reconnects and re-syncs on `visibilitychange` (iPhone background) and on `online`.
- Every event and every reconnect invalidates TanStack Query caches. Authoritative data always comes
  from HTTP.
- Notification queries never poll. The header bell is shared by all pages.

## 13. Not implemented (by instruction)

Web Push, email/LINE/SMS notifications, native push, real money transfers, external banking APIs, any
change to Family Location, registration modules or AI.

---

# v0.7 — External AI API, TOTP and access tokens (PHASE 0 REVIEW, awaiting approval)

Sources: `../../Family_Hub_Enhancement_SPEC_v0.7.md`, `../../Family_Hub_Implementation_Roadmap_v0.7.md`,
`../../CLAUDE_CODE_INSTRUCTIONS_v0.7.md` (all unchanged). This section is the Phase 0 deliverable: no
application code was changed. Evidence and the baseline are in IMPLEMENTATION_STATUS.md Part V.

## 14. Current architecture (verified 2026-11-30)

- **Containers.** frontend (nginx serving the SPA and proxying `/api/`, plus `location = /api/ws` for
  the WebSocket), backend (one uvicorn process, `app.main:app`), and db (PostgreSQL 16). Only the
  frontend publishes a port.
- **Routes.** 57 HTTP routes, all `/api/...`, plus the WebSocket `/api/ws`. The full inventory is in
  STATUS V.3. No route uses `/api/v1`, so the v0.7 prefix has **no path conflict**.
  - nginx sends all of `/api/` to the backend, so `/api/v1/...` needs no new proxy rule beyond the
    limits in §18.
  - FastAPI's own docs live at `/api/docs` and `/api/openapi.json`. They describe the **internal**
    API, are publicly reachable today, and declare OpenAPI 3.1.0.
- **Authentication.** HttpOnly session cookie `fh_session` (HMAC-hashed token in `sessions`). CSRF
  double-submit plus an Origin check on every non-GET router (`verify_csrf`). A login rate limiter
  runs in memory. Tokens are never put in URLs.
- **Authorization lives in the services, not in the routers.**
  - `family_svc.require_member` / `require_admin` return 404/403.
  - Notes: `_guard`, `_load_visible`, `_load_owned` enforce private-note isolation.
  - Bank: `_require_bank`, `_load_account(write=)` and `bank_requests` enforce role checks, row locks
    (`SELECT … FOR UPDATE`), the state machine, reservations and idempotency per account.
  - Every service takes `(db, family_id, user, …)`, so an external router can call the **same
    functions** with the token's user and family.
- **Transaction boundary.** One DB transaction per request (`get_db` commits on success).
  Notifications are inserted in the same transaction, and live events are published after commit.
- **Reusable as-is for v0.7.**
  - `notes.list_notes`, `get_note`, `create_note`, `apply_patch`
  - `family_svc.get_family`, `list_members`
  - `bank.list_accounts`, `account_detail`, `list_transactions`
  - `bank_requests.list_requests`, `create_request`, `banker_confirm`, `depositor_confirm`
  - `notifications.list_for`, `unread_count`
  - `security.hash_token` / `new_token` (256-bit, HMAC with `SESSION_SECRET`)
  - the `AppError` / structured error handler
  - the in-process scheduler pattern (interest) for cleanup jobs
  - the `system_feature_flags` table (runtime kill switch)
- **Not present yet.** No TOTP, encryption, QR code or bearer-token code. Python dependencies `pyotp`,
  `qrcode` and `cryptography` are not installed.

## 15. Blockers found in Phase 0 (decisions required before Phase 1)

**B1. Target AI client: ChatGPT custom GPT Actions are being retired.** Verified on OpenAI's official
pages on 2026-11-30 (quotes in STATUS V.5):
- "Custom GPTs are scheduled to retire on Dec 11, 2026." "The transition affects all ChatGPT plans."
- At retirement "custom GPTs and their GPT pages become inaccessible."
- "GPT custom actions do not transfer through the migration workflow … Rebuilding the connection
  may require a custom MCP server."

The replacement ("plugins" with connected apps, Apps SDK) is built on MCP, which v0.7 excludes
unless approved. Until Dec 11, GPT Actions support **API key (Basic/Bearer/custom header)** or
**OAuth**. The API key is entered in the GPT editor, which the docs describe only on the web.

Inferred (not verified): with a 24 h token the user would have to edit the GPT on the web every day.
Mobile configuration and mobile use of custom actions or connectors are **not documented**.

**Not verified on a real device.** I have no access to your phone or ChatGPT account. Only a manual
test can verify it.

**B2. The production domain currently hosts another site.**
- `https://kyotozuiryu.com/` returns 200 with the page title "English Reading — Sight Words" (served
  by nginx/1.24.0 on Ubuntu, 15.168.94.9).
- `/api/...` returns 404 there.
- Port 80 does not answer, so there is no HTTP→HTTPS redirect.
- The Let's Encrypt certificate expires on **2026-12-09**. With port 80 closed, HTTP-01 renewal will
  fail unless another method is used. This risk exists regardless of v0.7.
- Replacing the root domain removes that site. Its owner and host access are unknown to me.

## 16. Proposed implementation (applies if B1/B2 are resolved; nothing is final)

**External API as a mounted sub-application.** `app.mount("/api/v1", external_app)`:
- Its own generated OpenAPI contains **only** external routes, at `/api/v1/openapi.json`.
- `servers: [{url: PUBLIC_BASE_URL + "/api/v1"}]` with relative paths, so `/api/v1` is not
  duplicated.
- `/api/v1/ai-instructions.md` and, optionally, `/api/v1/docs`.
- No cookies or CSRF: bearer only (`Authorization: Bearer`). Tokens in query strings are rejected.
  No CORS.
- Business routes return 503 `external_api_disabled` while `EXTERNAL_API_ENABLED=false` or the kill
  switch is on.

**Endpoint mapping** (relative to `/api/v1`, scopes per SPEC §2):

| Endpoint | Service reused | Phase 1 change needed |
|---|---|---|
| GET `/me` | token + user | — |
| GET `/family`, `/family/members` | `family_svc.get_family`, `list_members` | — |
| GET `/notes`, `/notes/{id}` | `notes.list_notes`, `get_note` | pagination wrapper (list is sorted in Python) |
| GET `/categories` | note category enum + labels | — |
| POST `/notes` | `notes.create_note` (+ `apply_patch` in the same transaction) | allow optional category/date/recurrence on create (**D3**); private by default |
| GET `/bank/accounts` | `bank.list_accounts` + `reserved_amount` | — |
| GET `/bank/transactions?account_id=` | `bank.list_transactions` | default to the caller's single account |
| GET `/bank/requests?status=` | `bank_requests.list_requests` | pagination |
| POST `/bank/deposits`, `/bank/withdrawals` | `bank_requests.create_request` (existing per-account idempotency) | — |
| POST `/bank/requests/{id}/confirm` | `bank_requests.banker_confirm` | resolve the account from the request inside the token's family |
| POST `/bank/requests/{id}/acknowledge` | `bank_requests.depositor_confirm` | same |
| GET `/notifications`, `/notifications/unread-count` | `notifications.list_for`, `unread_count` | filter to the token's family (**D4**) |

Not exposed: cancel, reject, reversal, rates, manual interest, account administration, note
update/delete, location, AI.

**Token management and TOTP** live in **internal** session-authenticated routes
(`/api/security/...`, with CSRF), which are never part of the external schema:
- TOTP enrol, verify, recovery codes, reset, disable
- create token (fresh TOTP), list, revoke

**Request pipeline for `/api/v1` business routes, in order.** Enforced in the backend, independent of
any AI instructions:
1. body size
2. kill switch
3. bearer lookup by hash
4. expiry/revocation
5. active user plus **current** membership/role
6. scope
7. rate limits
8. Idempotency-Key replay or conflict
9. quota check and business call in **one** DB transaction
10. audit record

## 17. Proposed database changes (one additive migration `0006`)

| Table | Key columns / constraints |
|---|---|
| `user_totp_settings` | user_id PK→users, secret_encrypted (Fernet), enabled_at, last_used_step (replay protection, updated atomically), failed_attempts, locked_until, created/updated |
| `user_recovery_codes` | id, user_id, code_hash (HMAC), created_at, used_at; regeneration deletes the unused ones |
| `api_tokens` | id, name, token_hash UNIQUE, user_id, family_id, scopes text[], created_at, expires_at (= created + 24 h, CHECK ≤ 24 h), last_used_at, revoked_at; FK cascade from family membership |
| `api_usage_quotas` | (subject_type, subject_id, metric, window_start) UNIQUE, count — atomic `INSERT … ON CONFLICT DO UPDATE … RETURNING` |
| `api_idempotency_keys` | (user_id, family_id, operation, key) UNIQUE, body_hash, status_code, response JSONB, created_at |
| `api_audit_logs` | request_id, user/family/token ids, operation, resource_id, created_at, source_ip, result, error_code (no bodies, no credentials) |

**New Python dependencies:** `pyotp`, `qrcode` (SVG output, no Pillow), `cryptography` (Fernet).

**New secret:** `TOTP_ENCRYPTION_KEY` (env, never in the DB, backups or Git).

**Config (SPEC §8):**
- `PUBLIC_BASE_URL` and the `EXTERNAL_API_*` settings.
- The invariants are hard-coded: 2FA required, no refresh, at most 24 h. The
  `EXTERNAL_API_REQUIRE_2FA` and `EXTERNAL_API_REFRESH_TOKEN_ENABLED` settings are validated and
  cannot weaken them.

## 18. Proposed security controls

**nginx `location /api/v1/`:**
- `limit_req` per client IP (120/min), `limit_conn`
- `client_max_body_size 16k`, short timeouts
- `set_real_ip_from` only the configured proxy, so the IP is trusted only from that proxy

**Backend:**
- per-token, per-user, per-user-write and global per-minute limits: in memory (valid only with a
  single process, which is the case today)
- daily and total quotas: durable and atomic in PostgreSQL
- a token replacement never resets a quota, because quotas are keyed by user and family, not token

**Idempotency:**
- Notes: the new table.
- Bank: the existing per-account request keys, namespaced, plus the new table for replaying the
  response.
- A duplicate confirmation never books twice (existing locks and unique ledger key).

**Logging:** `Authorization` is never logged. Audit rows carry no bodies.

**TOTP:**
- RFC 6238, 30 s step, ±1 step window.
- Replay is blocked by storing the last used step and updating it atomically.
- QR codes are generated server-side as SVG and shown once. Enrolled secrets are never shown again.

## 19. UI changes (minimal, SPEC §7)

- **Entry point.** One new item, 「安全設定」, in the existing account menu (`AccountMenu`, next to
  「帳號設定」). It opens a Security Settings dialog in the existing Radix dialog style.
  - **2FA section:** status, set up (password re-entry, QR, code, recovery codes shown once),
    regenerate codes, reset/disable (password plus TOTP or recovery code).
  - **Access tokens section:** create (name, family select, scope checkboxes with
    `bank:confirm`/`bank:acknowledge` off by default, TOTP code) → shown once with copy button and
    fixed 24 h expiry; list (name/family/scopes/created/expiry/last used/status); revoke with
    confirmation.
- No other screen changes. No chatbox, audit dashboard or rate-limit dashboard.

## 20. Decisions requiring approval (proposals only; none is final)

| # | Decision | Proposal |
|---|---|---|
| **D1** | AI client (B1) | You test what your account offers today (see STATUS V.6). Choose: (a) a REST+OpenAPI client that still supports bearer tools; (b) approve an MCP adapter over the same service layer (separate approval, auth TBD); (c) build the REST API without a confirmed client. **Recommended:** decide before Phase 2. Phase 1 is client-independent. |
| **D2** | Production domain (B2) | Tell me what currently runs on kyotozuiryu.com, whether it may be replaced or moved, and how I may access that host. Fix the certificate renewal (port 80 or a DNS challenge) before Dec 9 regardless. |
| D3 | Fields allowed on external note creation | title, content, optional category, event_date and recurrence. Always private. `shared` is not allowed. |
| D4 | Notification scope per token | only the token's family (plus personal notifications without a family) |
| D5 | TOTP recovery and limits | 10 codes, single use, no expiry, regeneration invalidates old ones. 5 wrong codes → 15 min lock. Enrolment needs password re-entry; reset/disable needs password + TOTP or recovery code; tokens are revoked on reset/disable. |
| D6 | Rate limits and quotas | the SPEC §6 draft values; external API only (the website UI does not share them); daily boundary Asia/Taipei |
| D7 | Active tokens per user | 5 |
| D8 | Retention | idempotency keys 7 days; audit 90 days with a row cap. Daily cleanup in the existing in-process scheduler. |
| D9 | Public docs | `/api/v1/openapi.json` and `ai-instructions.md` public. `/api/v1/docs` off in production. Disable the internal `/api/docs` and `/api/openapi.json` in production (new setting). |
| D10 | IP allowlist | none (AI providers' egress IPs are not stable or documented) |
| D11 | Kill switch | env plus DB runtime flag (CLI). When on: business routes and token issuance return 503, metadata stays public, tokens are not revoked. Re-enabling restores unexpired tokens. |
| D12 | Extra verification for bank confirmation | none beyond the `bank:confirm`/`bank:acknowledge` scopes (off by default) |
| D13 | TOTP key loss | users re-enrol (documented); the key is backed up separately from the DB |

## 21. Phase gates and test plan (from the Roadmap; executed only after approval)

| Phase | Gate / tests |
|---|---|
| 1 Shared logic | the minimal service additions in §16; all 305 backend, 129 frontend and 8 E2E tests still pass; no data changes |
| 2 External API | isolated tests for every operation, scope, cross-user/family and private-note isolation, pagination, structured errors, no update/delete routes; disabled by default |
| 3 OpenAPI/discovery | schema validates (openapi-spec-validator); only external routes; unique operation IDs; examples; server URL = PUBLIC_BASE_URL; import test with the chosen client (D1) |
| 4 TOTP | test vectors (RFC 6238), invalid/replayed codes rejected, lock after limit, recovery single use, no secret in logs, login unchanged |
| 5 Tokens | 24 h fixed expiry (no sliding), revocation, fresh TOTP required, membership/role change takes effect immediately, raw token never stored |
| 6 UI | Vitest + E2E for enrol → create token → copy once → revoke; existing screens unchanged |
| 7 Abuse prevention | 429 on limits, concurrent quota (threads), token replacement keeps quota, idempotent replay and 409 on changed body, kill switch, website unaffected |
| 8 Integration | full regression (backend/frontend/E2E, migration + backup/restore) |
| 9 AI + deployment | real-client test (D1), deployment plan for D2, external API stays disabled until separately approved |

## 22. v0.7 REDUCED SCOPE — proof of concept (approved 2026-11-30, supersedes §15–21 where they conflict)

Phase 0 was accepted. The owner then reduced v0.7 to a proof of concept that validates the RESTful
API and AI-client feasibility with minimum effort and zero added cost. §14 (architecture) and the
B1/B2 findings remain valid. §16–21 are **deferred**, except as reused below.

**In scope:**
- `/api/v1` external REST API: family/members, notes (read + create), bank accounts/transactions,
  deposit/withdrawal requests, banker confirm, depositor acknowledge, notifications (read)
- generated external-only OpenAPI, Swagger UI, AI instructions, curl examples
- functional and regression tests
- isolated test identity: `EXTERNAL_API_TEST_*`

New notes are private by default; shared only when explicitly requested. No update or delete
operations.

**Deferred (not implemented, not reserved):** 2FA/TOTP, recovery codes, access tokens and token
management, expiry, scopes, OAuth, MCP, IP/user/global rate limits, quotas, a new idempotency
infrastructure, audit log, Security Settings UI, new tables, extra containers, paid services.

**Constraints:**
- No UI, database or migration changes.
- The live 8080 deployment, kyotozuiryu.com and its certificates are untouched.
- No commit or push.

### Design as implemented (Phase 1–2)

- **Sub-application** `backend/app/external/` mounted at `/api/v1` (`app.mount`):
  - Separate generated OpenAPI 3.1 containing only the external operations, with configurable
    `servers[0] = PUBLIC_BASE_URL + "/api/v1"`, relative paths and no security scheme (none is
    implemented).
  - Swagger UI at `/api/v1/docs`; `ai-instructions.md` served from `ai_instructions.md`.
  - An HTTP middleware returns 503 `external_api_disabled` for **every** `/api/v1` path while
    `EXTERNAL_API_ENABLED=false` (the default).
- **Identity** (`external/context.py`):
  - Only from `EXTERNAL_API_TEST_USER_ID` / `EXTERNAL_API_TEST_FAMILY_ID`, and only with
    `EXTERNAL_API_TEST_MODE=true`.
  - Re-validated on **every** request: valid UUIDs, the user exists and is currently a member;
    otherwise 503 `external_api_not_configured` (fail closed).
  - Request headers, query and body never choose the identity. Cookies are ignored.
  - Startup guard: the backend refuses to start if test mode is on with an HTTPS or production
    `PUBLIC_BASE_URL`/`APP_ORIGIN`.
- **Adapters** (`external/api.py`) call the existing services. Shared-logic changes are minimal and
  backward compatible:
  1. `notes.create_note(..., details: NotePatch | None)` applies category/date/sharing/recurrence
     with the existing `apply_patch` rules in the same transaction.
  2. `notifications.list_for/unread_count(..., family_id=None)` optionally scope to one family plus
     personal notifications.
  3. `bank_requests.account_of_request(db, family_id, request_id)` maps a request to its account
     inside the family (404 otherwise). The confirm and acknowledge calls then go through the
     unchanged `banker_confirm` / `depositor_confirm` (role checks, row locks, state machine,
     reservations, unique ledger key).
- **Idempotency:** the `Idempotency-Key` header is passed to the existing per-account request key
  (replay 200, mismatch 409). No new idempotency table.
- **Test environment:** `e2e/api-test-env.sh` (project `familyhub-apitest`, 127.0.0.1:8082, own
  volume), `e2e/api_seed.py` (seed data through the service layer), `e2e/compose.apitest.yaml`
  (enables the PoC), `e2e/api-curl-test.sh` (the documented curl examples as 34 checks).
  `compose.yaml` does not pass the `EXTERNAL_API_*` variables.

### Simplified roadmap

| Phase | Status |
|---|---|
| 1 External RESTful API | done |
| 2 OpenAPI, Swagger, AI instructions, curl examples | done (`EXTERNAL_API.md`) |
| 3 Functional + regression tests | see STATUS Part VI |
| 4 AI client integration evaluation | **not started**, waits for approval. B1 still applies: ChatGPT custom GPT Actions retire on 2026-12-11. |
