# Family Hub — Implementation Status

Last verified: 2026-11-27 on the test host (Ubuntu 24.04, Docker 28.1.1, Compose v2.33.1).
Every result below was executed. Nothing is claimed from inspection alone.

# Part VII — v0.7 Phase 4 PoC: Claude Code as the AI client (2026-12-01)

**Status: done. All 8 natural-language requests succeeded through the REST API. No defect was found
and no source code was changed.**

- **How it was run:**
  - Claude Code read `GET /api/v1/openapi.json` (18 operations) and `GET /api/v1/ai-instructions.md`.
  - It chose each operation and built each HTTP request from the schema alone.
  - Calls ran from the test host with curl to `http://localhost:8082/api/v1`, through nginx.
  - The `familyhub-apitest` project is bound to 127.0.0.1.
- **Not used:** PostgreSQL or the internal service functions.
- **Identity:** switched only with `sh e2e/api-test-env.sh as bob|alice`.
- **Not changed:** the live 8080 deployment (still up, healthy), kyotozuiryu.com, certificates.
- **No commit, no push.**

## VII.1 Requests and results

The agent first called `GET /me` (getMe), as the AI instructions require. Bob is a member and
depositor. Alice is an admin and banker.

| # | User intent | Identity | Operation | HTTP request | Parameters | API response | Answer to the user |
|---|---|---|---|---|---|---|---|
| 1 | Add a private note 「買牛奶」 | bob | createNote | `POST /notes` | `{"title":"買牛奶"}`. `shared` was left out, so the default `false` applies | 201, `shared:false`, `category:general` | 已新增私人筆記「買牛奶」，只有你看得到。 |
| 2 | Add a shared note 「倒垃圾」 that repeats every week | bob | createNote | `POST /notes` | `{"title":"倒垃圾","shared":true,"recurrence":"weekly"}` | 201, `shared:true`, `period_type:weekly`, `event_date:2026-12-01` (today, Asia/Taipei) | 已新增共享筆記「倒垃圾」，每週重複，從今天 2026-12-01 開始；家人都看得到。 |
| 3 | List all accessible notes | bob | listNotes | `GET /notes?limit=100` | `limit=100` | 200, `total:3`: 倒垃圾 (Bob, shared, weekly); 倒垃圾 (Alice, shared, weekly, 2030-01-07); 買牛奶 (Bob, private). Alice's private 買牛奶 is correctly **not** listed | Lists the 3 notes with owner, sharing and repeat. |
| 4 | Query my bank balance | bob | listBankAccounts, then getBankAccount | `GET /bank/accounts`, then `GET /bank/accounts/21d08bfc…` | path `account_id` taken from the first response | 200, `balance:300.00`, `reserved_amount:0.00`, `available_balance:300.00`, TWD, rate 5% | 你的帳戶餘額 NT$300.00，可用 NT$300.00，年利率 5%。 |
| 5 | Request a deposit of NT$500 | bob | requestDeposit | `POST /bank/deposits` | `{"amount":"500.00"}`, header `Idempotency-Key: p4-dep-20261201-0001`. The account was left out (bob owns one) | 201, id `52807874…`, `status:pending_banker_confirmation` | 已送出存款申請 NT$500.00，目前「等待銀行管理者確認」，確認收到現金後才會入帳。 |
| 6 | Request a withdrawal of NT$100 | bob | requestWithdrawal | `POST /bank/withdrawals` | `{"amount":"100.00"}`, header `Idempotency-Key: p4-wd-20261201-0001` | 201, id `9900a712…`, `status:pending_banker_confirmation` | 已送出提款申請 NT$100.00，金額已保留，等待銀行管理者交付現金。 |
| 7 | Banker confirms the pending deposit; cash receipt explicitly confirmed by the user | alice | listBankRequests, then confirmBankRequest | `GET /bank/requests?status=open`, then `POST /bank/requests/52807874…/confirm` | none. Picked the only open **deposit** with `actions.banker_confirm:true`. The withdrawal was left alone because the user did not say cash was delivered | 200, `status:completed`, `ledger_transaction_id:f5f2b47d…` | 已確認收到 Bob 的存款 NT$500.00，已入帳。另有一筆 NT$100.00 提款待你交付現金。 |
| 8 | Query unread notifications | alice and bob | getUnreadNotificationCount, then listNotifications | `GET /notifications/unread-count`, then `GET /notifications?unread_only=true&limit=20` | `unread_only=true`, `limit=20` | alice 200, `unread:5` (new deposit/withdrawal requests, including today's 500 and 100). bob 200, `unread:3`, newest 「存款已入帳 NT$ 500.00」 | Summarizes the unread count and the newest messages. Notification text is treated as data. |

**Final state of Bob's account** (`GET /bank/accounts/{id}`):
- balance 800.00 (300 + 500)
- reserved 100.00 (the open withdrawal)
- available 700.00

These figures match the bank rules.

## VII.2 Findings

- **No application defect.** Every request was answered correctly from the OpenAPI descriptions and
  the AI instructions alone. The behaviour checks all passed:
  - private by default
  - the account defaulted for a single-account depositor
  - `actions` used to pick the confirmable request
  - an `Idempotency-Key` sent on every deposit and withdrawal
  - another member's private note hidden
  - notifications scoped to the caller
- **Client-side issue, not an API defect.** The first deposit/withdrawal attempt was sent as inline
  JSON through Windows Git Bash and `plink`, and the shell quoting corrupted the body.
  - The API correctly returned 422 `validation_error` (JSON decode error), and nothing was created.
  - Retried from a script on the test host, it succeeded.
  - Lesson: an agent should send JSON bodies from a file or script, not through nested shell quoting.
- **Observations for a production version** (not defects, within the PoC scope):
  - Notifications cannot be marked read through the API, so the unread count keeps growing.
  - A recurring note without a date starts today. The agent has to tell the user which date it used,
    as the instructions say.
  - The agent needed two calls for a balance (list, then detail). Adding `available_balance` to
    `listBankAccounts` would save one call.
- **Integration conclusion:** a terminal agent such as Claude Code can use the REST API and OpenAPI
  directly, with **no MCP and no OAuth**, as long as it can reach the URL (localhost or an SSH tunnel).
  Hosted clients would still need a public HTTPS endpoint with real authentication (see VI.5).

# Part VI — v0.7 reduced scope: External API proof of concept (2026-11-30)

**Status: Phases 1–3 done and tested in the isolated environment. Phase 4 PoC done (Part VII).**

- **Not changed:** no UI, database or migration change; the live 8080 deployment; kyotozuiryu.com and
  its certificates.
- **No commit, no push.**
- Scope and design are in PLAN §22. Usage, startup and curl examples are in `EXTERNAL_API.md`.

## VI.1 Implemented endpoints (`/api/v1`, GET/POST only)

| Area | Endpoints |
|---|---|
| Family | `GET /me`, `GET /family`, `GET /family/members` |
| Notes | `GET /notes`, `GET /notes/{id}`, `GET /categories`, `POST /notes` |
| Bank | `GET /bank/accounts`, `GET /bank/accounts/{id}`, `GET /bank/accounts/{id}/transactions`, `GET /bank/requests`, `POST /bank/deposits`, `POST /bank/withdrawals`, `POST /bank/requests/{id}/confirm`, `POST /bank/requests/{id}/acknowledge` |
| Notifications | `GET /notifications`, `GET /notifications/unread-count` |
| Meta | `GET /openapi.json`, `GET /docs`, `GET /ai-instructions.md` |

That is 17 business operations plus `ai-instructions.md`: 18 operationIds.

## VI.2 Files

**New:**
- `backend/app/external/`: `__init__.py`, `app.py`, `api.py`, `context.py`, `schemas.py`,
  `ai_instructions.md`
- `backend/tests/test_external_api.py`
- `e2e/`: `api-test-env.sh`, `api-curl-test.sh`, `api_seed.py`, `compose.apitest.yaml`
- `EXTERNAL_API.md`

**Modified:**
- `backend/app/main.py`: mount and startup guard
- `backend/app/core/config.py`: `EXTERNAL_API_*`, `PUBLIC_BASE_URL`
- `backend/app/services/notes.py`: `create_note(..., details=None)`
- `backend/app/services/notifications.py`: optional `family_id`
- `backend/app/services/bank_requests.py`: `account_of_request`
- `.gitignore`: test-environment env files
- `IMPLEMENTATION_PLAN.md` (§22) and this file

**Unchanged:** frontend, nginx, `compose.yaml`, Dockerfiles, migrations.

## VI.3 Test results (executed 2026-11-30, isolated, non-production data)

| Suite | Result |
|---|---|
| Backend pytest (tmpfs test DB) | **326 passed** (305 existing + 21 new external-API tests) |
| Frontend Vitest + `tsc` (no frontend change) | **129 passed**, typecheck clean |
| Playwright E2E + persistence (`familyhub-e2e`, 8081, run on the final code) | **8 passed**, persistence **4/4 PASS** |
| Live 8080 deployment | untouched: 3 containers still up 3 days, healthy |
| curl checks through nginx in `familyhub-apitest` (127.0.0.1:8082), `e2e/api-curl-test.sh` | **36/36 passed** on a fresh environment. An earlier version of the script also passed twice in a row on the same data |
| Network exposure | port 8082 listens on `127.0.0.1` only; a request from another machine gets no connection |
| Independent code review (separate reviewer, read-only) | no correctness or security bugs against the requirements. Four minor gaps found and **fixed**: base-URL duplication, `COOKIE_SECURE` in the startup guard, JSON-only POSTs (blocks cross-site form posts), Host check (DNS rebinding) |

**New backend tests cover:**
- disabled API (503 on every path, including the schema and docs)
- fail-closed identity: empty, invalid, non-member, unknown user, test mode off
- identity cannot be chosen by the request; website cookies are ignored
- a member removed from the family is refused immediately
- startup guard: HTTPS, production domain, `COOKIE_SECURE`
- me, family and members for each role
- notes: private by default; shared, dated and recurring on request; private-note isolation;
  website parity; limits and validation; filters and pagination; categories
- no PUT/PATCH/DELETE: 405, and the schema contains only get/post
- deposit and withdrawal workflows for each role: duplicate confirmation, reservation, no deduction
  before acknowledgement
- `Idempotency-Key` replay (200) and mismatch (409)
- **6 concurrent confirmations post once**
- role and family isolation for accounts, requests and ids
- notifications scoped to the family
- OpenAPI content: exact path set, no internal routes, unique operationIds, no security scheme,
  server URL, examples, Idempotency-Key parameter
- Swagger UI and AI instructions
- the internal API is unchanged
- base URL normalisation; JSON-only POST; Host check

## VI.4 Known limitations

- **No authentication.** Anyone who reaches the port acts as the configured user. The environment is
  bound to 127.0.0.1 (use an SSH tunnel). Never expose it.
- **Deferred:** 2FA, access tokens, scopes, OAuth, MCP, rate limits, quotas, audit log.
- **Not exposed through the API:** cancel, reject, reversal, rates, interest, note edits and deletes,
  location. These stay on the website.
- **Retry protection** only for deposit/withdrawal requests (existing per-account key). Note creation
  has none.
- **OpenAPI 3.1.0** (FastAPI default). Compatibility with AI clients that only accept 3.0.x is
  untested.
- **Swagger UI** assets load from the jsDelivr CDN (FastAPI default).

## VI.5 Readiness for AI client integration (Phase 4 result: see Part VII)

- **Ready:**
  - a generated, validated external-only schema with operationIds, descriptions, examples and errors
  - AI instructions
  - an isolated environment with switchable identities
  - curl examples
- **Not ready for a hosted AI client:**
  - A hosted chat client needs a **publicly reachable HTTPS URL**, which this PoC must not have
    without authentication.
  - The schema deliberately declares no auth scheme.
  - Phase 0 blocker B1 still applies: ChatGPT custom GPT Actions retire on **2026-12-11**, and their
    replacement is MCP-based.
- **Options for Phase 4** (need approval):
  - local or desktop clients that can import OpenAPI tools and reach `localhost` through a tunnel
  - a temporary authenticated tunnel
  - adding a minimal auth layer first

# Part V — v0.7 Phase 0: architecture and compatibility review (2026-11-30)

**Status: Phase 0 complete. Waiting for approval. No Phase 1 work has started.**

- **Not changed:** no application source code, no deployment, no production change, no commit and no
  push.
- **Changed:** only `IMPLEMENTATION_PLAN.md` (§14–21) and this file.
- **Temporary script:** an inventory script ran in the isolated test container and was deleted
  afterwards.

## V.1 Phase status

| Phase | Status |
|---|---|
| 0 Architecture & compatibility review | **Done**. Findings and decisions are in PLAN §14–21 |
| 1–9 | **Not started.** Blocked on approval and on decisions D1 (AI client) and D2 (production domain) |

## V.2 Actual v0.6 status (evidence)

- **Git:** branch `family-hub` at `fb55cb5` (pushed to `origin/family-hub`), not merged into `main`.
  The v0.7 documents in `familywall/` are untracked.
- **Running deployment** (test host 172.17.32.17:8080, read-only checks):
  - 3 containers healthy, up 3 days; `/api/health` ok
  - schema `0005`
  - `BANK_INTEREST_AUTO_ENABLED=true`, `BANK_INTEREST_FIRST_MONTH=2026-12`, 0 settlements so far
  - plain HTTP (`COOKIE_SECURE=false`, `APP_ORIGIN=http://172.17.32.17:8080,…`)
  - 2 users, 1 open request and 2 notifications, which come from your acceptance testing
- **Backend process model:** the container runs a single
  `uvicorn app.main:app --host 0.0.0.0 --port 8000` (no `--workers`). In-memory limiters and the
  WebSocket manager are therefore valid.
- **Clock:** the test host is NTP-synchronized (`timedatectl`: synchronized yes, UTC). TOTP needs
  this. The production host's clock was **not** checked (no access).

## V.3 Route inventory, schema, OpenAPI (generated from the code in the isolated container)

- **Routes:**
  - 57 HTTP routes, all under `/api`: auth (13), families (13), notes (5), bank (18),
    location (3), notifications (4), health (1)
  - 1 WebSocket `/api/ws`
  - CSRF on every router except health
  - **None** under `/api/v1`, so no path conflict
  - FastAPI also serves `/api/docs`, `/api/openapi.json` (internal API, publicly reachable today),
    and `/docs/oauth2-redirect` (outside `/api`, so nginx serves the SPA there)
- **Tables (24):** users, sessions, families, family_members, family_invitations, family_modules,
  notes, banks, bank_accounts, bank_interest_rates, bank_transactions, bank_transaction_requests,
  bank_interest_settlements, notifications, registration_flows, registration_challenges,
  registration_grants, email_verifications, family_location_shares, family_member_locations,
  system_feature_flags, ai_entitlements, ai_budget_windows, ai_requests. None of the v0.7 tables
  exist yet.
- **OpenAPI:** the generated document declares `openapi: 3.1.0`.
- **nginx:** `client_max_body_size 1m` globally, `X-Real-IP $remote_addr`, no `limit_req`.

## V.4 Baseline tests (executed 2026-11-30, isolated, non-production data)

| Suite | Result |
|---|---|
| Backend pytest (tmpfs test DB) | **305 passed** |
| Frontend Vitest + `tsc` | **129 passed**, typecheck clean |
| Playwright E2E (`familyhub-e2e`, port 8081, removed afterwards) | **8 passed** (smoke, realtime, 6 games) |
| Persistence restart / recreate / down-up | **4/4 PASS** |

## V.5 Target AI client compatibility (official OpenAI pages, read 2026-11-30)

**Verified (quoted from the pages):**
- Custom GPT retirement and migration FAQ:
  - "Custom GPTs are scheduled to retire on Dec 11, 2026."
  - "The transition affects all ChatGPT plans."
  - "At the applicable retirement date, custom GPTs and their GPT pages become inaccessible."
  - "GPT custom actions do not transfer through the migration workflow."
  - "Rebuilding the connection may require a custom MCP server and technical setup."
  - New GPT creation already ended on Oct 26, 2026 for affected Enterprise workspaces. No cutoff is
    stated for individual plans.
- Configuring actions in GPTs / GPT Action authentication:
  - Authentication is None, API key (Basic, Bearer, custom header) or OAuth.
  - The schema is "an OpenAPI specification in JSON or YAML". No version or size limit is stated.
  - OAuth is per user, and ChatGPT expects "an access token and optionally a refresh token".
  - "A GPT can use either apps or actions, but not both."
- Apps SDK: "built on the Model Context Protocol (MCP)".

**Not stated on any official page read:**
- whether actions or connectors can be configured or used from the **mobile** app
- the authentication methods for custom MCP connectors
- whether an API key is per GPT or per user

**Inferred (not verified):**
- An API key lives in the GPT configuration (web editor). A fixed 24 h token would therefore need a
  daily manual edit.
- After Dec 11 an OpenAPI+bearer integration with ChatGPT is not possible without MCP.

**Not done:** nothing was tested on a real ChatGPT account or phone. That needs your device.

**Secondary sources:** ai-toolbox.co blog posts claim GPT creation is limited to
Business/Enterprise/Edu since 2026-09-16. This is **not** confirmed by OpenAI's pages.

Sources:
- https://help.openai.com/en/articles/20001519-custom-gpt-retirement-and-migration-faq
- https://help.openai.com/en/articles/9442513-configuring-actions-in-gpts
- https://developers.openai.com/api/docs/actions/authentication
- https://help.openai.com/en/articles/12515353-building-with-the-apps-sdk
- https://openai.com/index/introducing-apps-in-chatgpt/

## V.6 Manual checks requested from the owner (about 10 minutes)

1. On chatgpt.com (web) with your account: can you still **create** a new GPT, and does
   Configure → **Create new action** exist?
2. Do Settings → Apps / Connectors → **Developer mode** or custom connectors appear for your plan?
3. In the ChatGPT **mobile** app: do custom GPTs or connectors appear, and can a GPT with an action be
   used there?
4. Which plan does the account have (Free/Plus/Pro/Business)?

## V.7 Production target (read-only probe of the public site, 2026-11-30)

- `https://kyotozuiryu.com/`: 200, `Server: nginx/1.24.0 (Ubuntu)`, IP 15.168.94.9, page title
  "English Reading — Sight Words". `/api/health`, `/api/v1/openapi.json`, `/api/docs` and
  `/robots.txt` return 404.
- TLS: Let's Encrypt (CN kyotozuiryu.com), valid from 2026-09-10, **expires 2026-12-09**.
- `http://kyotozuiryu.com/` (port 80): no response, so no redirect and likely no HTTP-01 renewal.
- Replacing the root site would remove the current site. **No access to that host was attempted.**

# Part 0 — Enhancement v0.6 (Family Bank workflows, monthly interest, Notification Center, WebSocket)

Built and tested in the separate copy `/root/familyhub-v2`.

**Deployed with approval to http://172.17.32.17:8080 (`/root/familyhub`) on 2026-11-27:**

**Backup** (taken first): `/root/backups/familyhub-pre-v06-20261127-095523/` (root-only, mode 700). It contains:
- `db.dump` (pg_dump -Fc) and its sha256
- `source-v05.tgz` (v0.5 tree incl. `.env`)
- `snapshot.txt`

The v0.5 images are tagged `familyhub-backend:v05-rollback` and `familyhub-frontend:v05-rollback`.

**Backup verified:** the dump was restored into a throwaway PostgreSQL. Its row counts and content
checksums were identical to the live database.

**Migration:** `0004 → 0005` applied on start. Pre-existing tables (users, families, members,
modules, notes, banks, accounts, rates, transactions, balances) had identical row counts and
content checksums before and after, including after the smoke tests. The new tables are empty.

**Active configuration:**
- `BANK_INTEREST_AUTO_ENABLED=true`, `BANK_INTEREST_FIRST_MONTH=2026-12`
- run after 00:05 Asia/Taipei; check interval 300 s
- registration: Canvas game only (unchanged, via `compose.override.yaml`)

A read-only check on the live backend showed:
- nothing is due before 2027-01-01 00:05
- 2026-12 is posted 2027-01-01
- after downtime, months are caught up in order
- manual interest is refused, so it cannot overlap the automatic periods
- November 2026 and earlier are never settled automatically

**Checks after deployment:**
- 3 containers healthy, 0 restarts, no errors in the backend log.
- WebSocket handshakes pass through nginx to uvicorn. No session, a forged session and a foreign
  Origin are all refused (403).
- An *authenticated* live connection was verified only on the isolated E2E stack. On the live site
  it awaits the owner's login during acceptance testing.
- HTTP smoke: health, SPA, 401 without login, 403 without CSRF, new paths in OpenAPI, security
  headers.
- Read-only browser check: login and register pages, protected-route redirect, no JS errors.
- No data was written: no requests, notifications, settlements or sessions.

**Rollback:** `/root/familyhub-rollback-v06.sh`, prepared but not executed.
- Default mode `schema`: `alembic downgrade 0004` (drops only the v0.6 tables), then restores the
  v0.5 source and images.
- Mode `full`: restores the pre-v0.6 dump. Data written after the deployment is lost.
- Both modes take a safety dump first and never remove the volume.
- The downgrade step is covered by the backend tests. The full script was **not** rehearsed against
  this deployment.

## 0.1 Status by requirement

| ID | Requirement | Status |
|---|---|---|
| BANK-01 | Opening date recorded by the system, no manual field | **Implemented, tested** (API rejects `opening_date`; UI has no date field; existing dates kept) |
| BANK-02 | Interest from daily balances | **Implemented, tested** (approved rules; spec example 50.68 → 12,050.68) |
| BANK-03 | Monthly settlement, posted on the 1st | **Implemented, tested, disabled by default.** Activation is a deployment setting (`BANK_INTEREST_AUTO_ENABLED`, `BANK_INTEREST_FIRST_MONTH`) and has not been switched on anywhere |
| BANK-04 | Deposit request → banker confirms received → booked | **Implemented, tested** (API, UI, E2E) |
| BANK-05 | Withdrawal request → banker delivered → depositor received → deducted | **Implemented, tested** (API, UI, E2E) |
| BANK-04/05 extra (approved) | Reservation, cancel and reject before banker confirmation, no cancel after delivery | **Implemented, tested** |
| NOTIFY-01 | Shared in-app Notification Center (header bell) | **Implemented, tested** |
| NOTIFY-02 | WebSocket real-time, no polling | **Implemented, tested** (FastAPI + nginx + React; E2E through nginx) |
| NOTIFY-03 | Stored in PostgreSQL, synced after reconnect | **Implemented, tested** (E2E: notification created while offline appears after reconnect; survives restart/recreate/down-up) |
| Retention policy | How long notifications are kept | **Pending decision.** Nothing is deleted |
| Disputes after delivery | Resolution process | **Out of this release** (approved: handled outside the app) |

## 0.2 Phases

| Phase | Status |
|---|---|
| 1 Account opening | Done, tested |
| 2 Request workflows | Done, tested. Unbound accounts and banker-as-depositor follow the approved rules |
| 3 Monthly interest | Done, tested. **Off** until activated |
| 4 Notification Center | Done, tested. Bank events: deposit/withdrawal requested, deposit completed, withdrawal delivered, withdrawal completed, request rejected, request cancelled, interest posted, rate changed |
| 5 WebSocket | Done, tested (Chromium). **Not tested on a real iPhone/Safari** |
| 6 Integration/regression | Done (results below) |

## 0.3 Test results (executed 2026-11-27)

| Suite | Before v0.6 | After |
|---|---|---|
| Backend pytest (PostgreSQL 16, separate tmpfs DB) | 254 | **305 passed** |
| Frontend Vitest | 110 | **129 passed** |
| `tsc --noEmit` + `vite build` (in `Dockerfile.frontend`) | pass | **pass** |
| Playwright E2E, isolated `familyhub-e2e` stack | 7 | **8 passed** (smoke, realtime, 6 games) |
| Persistence after restart / recreate / down-up | 4/4 | **4/4 PASS**, now also checks notifications (5, 1 unread) and the open request |
| Upgrade with existing bank data (v0.5 schema + direct deposit → head) | – | **pass** |

New backend tests (51):
- **Requests** (21): `test_bank_requests.py`
  - opening date set by the system
  - deposit flow
  - withdrawal needs both confirmations; no deduction before the depositor confirms
  - duplicate confirmations do not book twice
  - reservation blocks over-commitment
  - cancel and reject release the reservation
  - idempotent submission, invalid amounts
  - the client cannot set state or balance; direct writes to a bound account are refused
  - unbound accounts are recorded directly; banker-as-depositor needs two steps
  - cross-family and role isolation
  - a reversal cannot undercut reservations
  - **8 concurrent withdrawal requests: exactly 3 reserved**
  - **6 concurrent banker confirmations and 6 concurrent depositor confirmations book once**
  - **cancel racing confirm: exactly one wins**
  - correct recipient for every event; a failed operation creates no notification
- **Interest** (18): `test_bank_interest.py`
  - spec example, constant balance, leap year (366), year boundary
  - rate change mid-month, mid-month opening, zero interest
  - half-up rounding applied once to unrounded daily sums
  - same-day deposit and withdrawal
  - disabled by default; invalid activation config rejected
  - posting on the 1st only after 00:05
  - repeated runs post once; **5 concurrent runs settle once**
  - **downtime recovery: 4 missed months in order, with compounding**
  - first month respected, no historical recalculation, old manual interest kept
  - zero interest recorded without a ledger entry
  - closed-period rules: no backdating, no manual interest, reversal booked today
  - pending deposits earn nothing; reservations do not reduce interest
  - **partial failure retried without skipping a month**
  - rate change notifies the depositor and cannot be backdated
- **Notifications and WebSocket** (11): `test_notifications_ws.py`
  - unread count, cursor paging, mark read, mark all read; history kept
  - reading does not complete a transaction
  - isolation between users and families
  - notifications disappear after leaving the family
  - rollback means no row and nothing published
  - a delivery failure does not affect the financial transaction
  - WS rejects unauthenticated clients, foreign Origin and missing Origin
  - hello with unread count; live delivery to all tabs; read-state sync; ping/pong
  - logout closes the socket
  - session expiry is detected (4401)
  - events reach only current family members
- **Upgrade** (1): existing bank data survives migration 0005.
- **Adapted:** 12 MVP bank tests now post directly only on an **unbound** account, or fund a bound
  account through the request workflow. The assertions themselves are unchanged. The rate test follows
  the approved no-backdating rule.

New frontend tests (19):
- **Bell**:
  - count, read/unread states, time
  - opening an item marks it read and navigates
  - mark all, empty state
  - **no polling** over 10 minutes of fake time
  - de-duplication
- **Real-time client** (fake socket):
  - URL ws/wss without a token
  - one shared connection
  - hello/notification/bank events invalidate the right caches; pong
  - **reconnect with backoff and re-sync**
  - watchdog for dead connections
  - **foreground return reconnects immediately** (iPhone case)
  - session end and logout stop reconnecting
- **Header integration.**
- **Bank UI**:
  - no opening-date field
  - a withdrawal above the available balance is blocked
  - the request body contains no date or status
  - only allowed actions are shown, and each calls the server
  - reject requires a reason

E2E (real Chromium, through nginx):
- Bob submits a deposit request. Alice's open page shows the request and the bell badge **live**.
- Alice confirms; Bob's phone page shows the new balance live.
- Withdrawal:
  - the amount is reserved and the available balance is shown
  - the banker confirms delivery, and nothing is deducted yet
  - the depositor confirms, and it is deducted
- The UI blocks over-commitment. The server refuses direct writes to the bound account (409 for the
  banker, 403 for the depositor).
- Manual interest and a reversal work.
- Bob leaves the app; Alice rejects his request; on return Bob sees 3 unread and the rejection
  reason; mark all read.
- A foreign-Origin WS handshake is refused with 403.
- `realtime.spec.ts`:
  - one shared connection across navigation
  - the connection is cut and kept down while Bob creates a request; the app retries with backoff
  - when the network returns it reconnects and shows the missed notification and the pending request
  - logout stops reconnecting

## 0.4 Database (migration `0005_bank_requests_notifications`, additive)

- `bank_transaction_requests`:
  - columns: kind, amount NUMERIC(18,2) > 0, memo, status, requested_by, confirmation times and
    actors, closed time/by, reject reason, `ledger_transaction_id`
  - check constraints: status, kind, positive amount, completed ⇔ ledger entry, no depositor step
    for deposits
  - unique: (account, idempotency key) and `ledger_transaction_id`
- `bank_interest_settlements`:
  - columns: account, `period_month` (1st of the month, check), amount ≥ 0, transaction (unique,
    nullable), posted date, executed at
  - **unique (account, period_month)**
- `notifications`:
  - columns: recipient, family, module, event type, title, message, resource type/id, link,
    created/read times
  - indexes on recipient
- No existing table or row is modified.

## 0.5 Decisions made without explicit guidance

See `IMPLEMENTATION_PLAN.md` §11 "Derived decisions" and these points:
- Notifications are scoped per family membership: after leaving a family, its notifications are
  hidden and live events stop.
- Several WebSocket implementation values were my choice:
  - heartbeat 25 s, session recheck 60 s, client watchdog 70 s
  - backoff 1 s to 30 s with jitter
  - nginx read timeout 120 s
- `GET /families/{fid}/bank/requests` (bank-wide pending list) and the per-account request list are
  additions for the banker and depositor UIs.

## 0.6 Known limitations and risks

- **Not tested on real iPhone Safari or other real phones.** Foreground recovery was tested with jsdom
  unit tests only, and Chromium emulation does not suspend sockets. CSP `connect-src 'self'` covers
  same-origin `ws:`/`wss:` in current browsers; very old Safari versions may need an explicit entry.
- **WSS/HTTPS not tested** (no certificate in the test environment). The client picks `wss://`
  automatically on HTTPS.
- **Single backend process required** for live events. Multiple workers need cross-process distribution
  (not implemented, documented).
- The in-process interest scheduler stops with the backend. It catches up after restart, but it was
  verified with controlled clocks, not across a real month boundary.
- Automatic interest has **not been activated** in any environment. Activating it on the deployment
  is an approval step (choose `BANK_INTEREST_FIRST_MONTH`).
- Notification retention is not decided, so the table grows without limit (small at family scale).
- Disputes after a delivered withdrawal have no in-app process (approved). Such a request stays in
  「等待存款人確認收到」 and its amount stays reserved until the depositor confirms.
- `npm audit` dev-tool advisories, unchanged from v0.5.

## 0.7 Local verification

```sh
docker compose -f compose.test.yaml run --rm backend-test && docker compose -f compose.test.yaml down -v
(cd frontend && npm ci && npm test && npm run build)
sh e2e/run-e2e.sh        # isolated stack on 127.0.0.1:8081, removed afterwards
```

## 0.8 Deployment tooling (added after the v0.6 deployment)

`deploy/deploy.sh` (one-command install/upgrade/restore), `deploy/backup.sh`, and the templates
`deploy/registration.local.example.yaml`, `deploy/compose.override.example.yaml`, `deploy/Caddyfile.example`.
Tested on the test host in two throwaway Compose projects (ports 8082/8083, removed afterwards; 8080
untouched):
- first install (random secrets, Canvas-only registration, interest from 2026-12, schema 0005, healthy)
- input validation (no .env written on errors)
- re-run as upgrade (verified backup first, secrets unchanged, override kept)
- email mode without SMTP refused
- restore of that backup into a new empty instance (data present)
- restore over existing data refused with nothing changed
- answering "n" at the prompt cancels

Not tested: a real HTTPS reverse proxy in front, and hosts other than this Ubuntu 24.04 + Docker 28 machine.

# Part A — Enhancement release (Family_Hub_Enhancement_SPEC_v0.5)

Built and tested in the separate copy `/root/familyhub-v2` on the test host.

**Deployed (with approval) to `/root/familyhub` → http://172.17.32.17:8080 on 2026-11-27, option A:**
- Backup before upgrade: `/root/familyhub-backup-pre-enhancement-20261127-084124.dump` (pg_dump -Fc).
- Migrations 0001 → 0004 applied on start. Data before and after was identical: 1 user, 1 family,
  1 note, 0 bank transactions.
- Registration: **Canvas game only, email verification off** (no SMTP yet). This is set by
  `/root/familyhub/compose.override.yaml` + `registration.local.yaml` (mounted as
  `REGISTRATION_CONFIG`). The shipped default YAML in the image is unchanged. To turn email on later,
  add `email_verification` to that file, set `EMAIL_*`/`SMTP_*` in `.env` and run `docker compose up -d`.
- Verified after deployment: all 3 services healthy; `/api/health` ok; the registration config
  reports `["canvas_game"]`; the new CSP and Permissions-Policy headers are served. A read-only
  Playwright check showed the register page with steps 基本資料 → 遊戲驗證, the `#F0EDE6` background,
  and the login page. It created no data.
- Family Location cannot share on this plain-HTTP address (the browser requires HTTPS). The page
  explains this.

## A1. Phase status

| Phase | Status | Notes |
|---|---|---|
| 1 UI / UX and RWD | **Done, tested** | Palette from the spec, centralised in `frontend/src/theme/colors.ts`. Page background `#F0EDE6`. Saturated module cards, fixed-height cards, subtle shadows. Grid: 1 column below 360 px, 2 on phones, 3 on tablets, 4 on desktop. Bank transaction rows are tuned for mobile and memos wrap to 2 lines. No horizontal scroll at phone width (E2E). |
| 2 Notes text limits | **Done, tested** | Title 40 / content 200 weighted units (ASCII 1, other 2), shown as `used/limit`. Enforced on create and on text edit. IME composition and paste are never truncated. Old oversized notes are kept and can still get metadata edits. Card clamps the title to 2 lines and the content to 4. |
| 3 Canvas game + email verification | **Done, tested** (SMTP delivery not tested) | All six games, YAML config, server-side replay validation, challenge/grant/code lifecycle, all four module combinations. Email is tested with the in-memory outbox (unit tests) and the file outbox (E2E). |
| 4 AI infrastructure | **Done as a foundation, mock only** | Provider interface, mock, feature flag (off), kill switch (env + DB), entitlements, per-user/family/minute quotas, global concurrency, daily and monthly budget with atomic reservation and settlement, retries, idempotency, future schemas, operator CLI. No endpoint, no UI, no external call. |
| 5 Family Location | **Done, tested on localhost (Chromium)** | Opt-in per family, last position only, Leaflet + OpenStreetMap-compatible tiles, stale marking, revocation, cascade delete on leave. **Not tested over HTTPS or on real phones.** |
| 6 LLM smart notes | **Deferred** | Not implemented (as instructed). |

## A2. Test results (executed 2026-11-27)

| Suite | Before | After | Command |
|---|---|---|---|
| Backend pytest (real PostgreSQL 16, separate tmpfs DB) | 84 passed | **254 passed** (the 4 new test files also re-run 3× for stability: 143 passed each time) | `docker compose -f compose.test.yaml run --rm backend-test` |
| Frontend Vitest | 39 passed | **110 passed** | `npm ci && npm test` in `node:22-alpine` |
| `tsc --noEmit` + `vite build` | pass | **pass** (also inside `Dockerfile.frontend`) | `npm run build` |
| `docker compose config --quiet` (with `.env.example` + dummy secrets) | pass | **pass** | |
| Playwright E2E, isolated `familyhub-e2e` stack | 1 passed | **7 passed** (smoke + 6 games) | `sh e2e/run-e2e.sh` |
| Persistence after E2E / restart / force-recreate / down+up | 4/4 | **4/4 PASS** | part of `run-e2e.sh` |
| Upgrade of MVP data (revision 0001 data → head) | – | **pass** (pytest `test_upgrade_from_mvp`) | |

New backend tests (170):
- **Text limits**:
  - weighted counting (CJK, NFC, emoji, full-width, line breaks)
  - 422 on create and on patch
  - oversized legacy notes preserved, with metadata-only edits allowed
  - no echo of the submitted text
- **Registration** (`test_registration.py`, `test_canvas_games.py`, `test_game_fixture_parity.py`):
  - shipped YAML equals the spec, and 13 invalid configurations are rejected
  - all 4 module combinations
  - a missing grant blocks account creation, and direct register API calls are blocked
  - basic validation cannot be disabled
  - forged scores, garbage taps, machine-speed taps and pre-computed instant submissions are rejected
  - attempt exhaustion, replay (409) and expiry
  - a new challenge invalidates the old one, and challenges and grants are bound to their flow
  - challenge limit per flow, random selection and the accessible alternative
  - each game enabled alone, and all six validators: correct play, random taps, incomplete play, duplicate hits, timeline checks
  - Monte Carlo random tapping (≤ 12 of 400 runs, 3 %, may pass per game)
  - **6 concurrent account completions → exactly 1 account**
  - grants and flows are single-use, and grants and flows expire, with cleanup
  - email requires the game grant, and wrong codes, expiry and the 5-attempt limit work
  - a resend invalidates the old code, with cooldown and send limit
  - codes are bound to the flow
  - **same responses for a used and an unused address**
  - delivery not configured → 503 at start
  - no plaintext codes or tokens are stored
- **AI** (`test_ai_gateway.py`, mock provider only):
  - off by default, no AI routes
  - env and DB kill switch, with manual notes still working while it is on
  - unknown prices are refused, and entitlement is required
  - input and output caps
  - fixed-precision cost, rounded up
  - settlement
  - idempotency
  - per-minute, per-user, per-entitlement and per-family limits
  - daily and monthly budget exhaustion
  - timeout keeps the reservation and the retry re-reserves
  - repeated timeouts, then reconciliation
  - missing usage
  - billable and non-billable errors
  - **global concurrency (2 of 6)**
  - **8 concurrent reservations against the budget (exactly 3)**
  - concurrent identical keys (the provider is called once)
  - future schema rules
  - operator CLI (entitle, kill switch, status)
- **Location** (`test_location.py`):
  - off by default, and share/report/view
  - revocation deletes immediately
  - an admin cannot act for others (extra `user_id` → 422)
  - cross-family 404, and joining a family does not enable sharing
  - leave and removal cascade
  - out-of-order and duplicate fixes are rejected
  - future or too-old fixes, invalid coordinates and naive timestamps are rejected
  - rate limit
  - stale flag
  - module disable
  - CSRF
  - Family Home summary
  - **concurrent report vs. revocation (10 rounds, never leaves a position)**

New frontend tests (71):
- **UI and notes**:
  - palette and Tailwind parity
  - new colour rules
  - weighted counter
  - over-limit blocks saving without truncating
  - paste
  - **IME composition** (no validation or cut while composing)
  - oversized legacy note: a title-only edit sends only the title
  - card clamping
- **Games**:
  - the shared fixture: TypeScript replay = Python validator for every case of all six games
  - fold math
  - pointer mapping for mouse and touch, right-click ignored
  - keyboard alternative
  - number sequence, shape matching and odd one out completed with the keyboard
  - moving games offer the accessible alternative
- **Registration page**: steps per module combination, required email, delivery not configured,
  full flow with a wrong code and a resend, failed then expired game.
- **Location**:
  - reporter: watchPosition, cached fixes ignored, 50 m / 60 s rule, timer, foreground refresh, stop clears everything, permission denied, back-off, no concurrent uploads, server stop, unsupported browser, haversine
  - page: statuses, accuracy, capture and update time, stale badge, opt-in flow, permission denied, HTTPS message, stop sharing stops the watcher

E2E (real Chromium, isolated stack with the file outbox):
- **Smoke flow**:
  - both users register through game + email (Alice with the mouse, Bob with touch on iPhone 13 emulation)
  - weighted title limit blocks saving in the UI, and the API returns 422
  - the new card colour (`#FFE477` for 2 days)
  - all MVP regression steps (family, invitation, notes, bank, depositor read-only, isolation, logout)
  - **location**: Bob enables sharing (browser geolocation permission), Alice sees position, accuracy and capture time on the Leaflet map with OSM attribution, cannot report for Bob (422/403), and Bob's position disappears when he stops sharing
- **Each game enabled alone**:
  - number sequence (keyboard), odd one out (mouse), shape matching (touch)
  - moving ball (mouse), whack-a-mole (touch), bubble pop (mouse)

  The moving games are played by reading the canvas pixels, which also shows that the games can
  be automated (see risks).

## A3. Database changes (Alembic, additive only)

| Revision | Content |
|---|---|
| `0002_registration_security` | `registration_flows`, `registration_challenges`, `registration_grants`, `email_verifications`; `users.email` (nullable, indexed, not unique), `users.email_verified_at` (nullable) |
| `0003_ai_foundation` | `system_feature_flags`, `ai_entitlements`, `ai_budget_windows`, `ai_requests` |
| `0004_family_location` | `family_location_shares`, `family_member_locations` (composite FK to `family_members`, ON DELETE CASCADE) |

No existing column, constraint or row is changed. A test asserts the migrated schema equals the models.

## A4. Decisions made without explicit guidance

1. Email addresses are **not unique** (avoids enumeration; parents may register children). Usernames
   stay unique and still report "taken" (unchanged MVP behaviour).
2. Email verification uses a **6-digit code** typed into the registration page (no link).
3. With email verification enabled but no delivery configured, the backend **starts**, but new sign-ups
   are refused with a clear message (fresh installs still come up; nothing bypasses verification).
4. Email is only sent after the game grant (spec order), resend cooldown 30 s, max 5 sends per flow,
   5 wrong code attempts invalidate a code, flows live 30 min, game grant 15 min, email grant 10 min,
   max 10 challenges per flow. These are internal constants, documented here.
5. `/api/auth/email/send` handles first send and resend; `/api/auth/email/resend` is an alias (spec name).
6. Game timing rules: ≥ 50 ms between taps, ≥ 1.5 s total, timeline ≤ server-observed time + 1.5 s;
   miss caps 15 (ball), 8 (whack-a-mole), 12 (bubbles); error caps 3 (numbers, odd one out) and 2
   (shape matching: with 4 its random-tapping pass rate was about 2.5 %).
7. Accessible alternative = keyboard-operable static games (labelled targets); moving games link to it.
8. Location module enabled by default per family (the card shows), sharing off by default per member.
   Server rejects fixes older than 10 min or > 2 min in the future and more than one report per 10 s.
9. CSP `img-src` allows `https:` so the tile provider can be changed by configuration only.
10. AI quotas use the spec's proposed numbers as defaults (configurable); the family limit default (30/day)
    is my choice. Prices are unset by default, which blocks all AI use.
11. Registration config is baked into the image (rebuild to change) or mounted via `REGISTRATION_CONFIG`.

## A5. Known issues and limitations

- **SMTP delivery not tested** (no provider configured; none may be enabled without approval).
- **HTTPS not tested**; geolocation therefore tested only on `http://localhost` (a secure context).
  On the existing plain-HTTP LAN deployment the location page shows that HTTPS is required.
- **No real mobile devices** tested: Chromium with iPhone 13 / Pixel 7 emulation only. No Safari/Firefox.
- Background location is impossible for a web page (locked phone, background tab, closed browser).
- Moving games (ball, whack-a-mole, bubbles) are not keyboard or screen-reader operable; the
  alternative is a static game. Screen-reader use of the static games was not tested with real AT.
- Canvas games can be automated (the E2E suite does it by reading pixels). They raise the cost of bulk
  sign-ups; they do not prove a human.
- Registration has no IP/global rate limit (explicitly excluded): an attacker can create many pending
  flows (rows are small and purged after 30 min) and, after passing a game, trigger up to 5 emails per
  flow. Evaluate provider cost/abuse before public operation.
- OpenStreetMap's public tiles are for light use only; heavier use needs another provider.
- The note title/content DB constraints still allow the MVP maxima (200/20000 chars); the new limits
  are enforced by the API.
- `npm audit` reports advisories in the dev toolchain (vite/esbuild dev server, vitest); they do not
  affect the built static files. Not upgraded to avoid unrelated changes.
- Frontend bundle grew (Leaflet): one JS chunk; code-splitting not done.
- AI: no admin UI or endpoint (CLI only, tested); reconciliation of `unknown_usage` attempts is a manual call.

## A6. Remaining security risks

- Bots that solve canvas games (demonstrated) combined with the excluded rate limits.
- Email abuse/cost once SMTP is enabled (bounded to 5 sends per flow, but flows are unlimited).
- Location data is sensitive: it is protected by membership checks and opt-in, transported over
  HTTP on the current LAN deployment (unusable there anyway; HTTPS required for real use).
- GPS spoofing cannot be prevented by a web app (documented, not claimed).
- If an AI provider is added later: API key leakage could bypass local limits; provider-side limits
  and revocation are required (spec §5).

## A7. Not implemented (by instruction)

LLM integration and smart notes (Phase 6), any AI UI/endpoint, IP/global rate limits, disposable email
blocking, Turnstile, registration invite codes, SMS, OAuth, account management/deletion, Family Finance,
bank integration, Property/Documents/Education, VVIP deployment, subscriptions/payments, native apps,
geofencing, arrival notifications, SOS, location history.

## A8. Local deployment and verification

```sh
cp .env.example .env            # set POSTGRES_PASSWORD, SESSION_SECRET (openssl rand -hex 32)
# registration: configure SMTP in .env, or remove email_verification from backend/config/registration.yaml
docker compose up -d --build    # applies migrations 0002-0004 automatically
docker compose -f compose.test.yaml run --rm backend-test && docker compose -f compose.test.yaml down -v
(cd frontend && npm ci && npm test && npm run build)
sh e2e/run-e2e.sh               # isolated stack on 127.0.0.1:8081, removed afterwards
```
Location sharing needs HTTPS (see README §2) or `http://localhost`.

---

# Part B — MVP (previous release)

## 1. Completed features

### Platform
- Modular monolith. Notes and Bank never import each other. They plug into family membership through
  hooks (removal guards, Family Home summaries) and a module registry on both backend and frontend.
- Alembic migration `0001` creates all 11 tables with FKs, check constraints, unique constraints,
  identity sequences and indexes. A test asserts the migrated schema equals the SQLAlchemy models.
- `/api/health` checks DB connectivity and returns no secrets. Healthchecks exist for db, backend and
  frontend. Restart policy is `unless-stopped`.
- Migrations run automatically on backend start (`alembic upgrade head`, non-destructive).

### Users and auth
- Register (normalized unique username, display name, Argon2id hash), login, logout, `GET/PATCH /auth/me`.
- Opaque 256-bit session token. The DB stores an HMAC-SHA256 hash. Cookie is HttpOnly + SameSite=Lax +
  configurable Secure. Sessions expire and are revoked on logout. The session is rotated on login.
- CSRF: double-submit token plus Origin/Referer allow-list plus `Sec-Fetch-Site` check, covering login
  and register too.
- Login rate limiting: per username and per IP, returns 429. Login errors are generic. 422 responses
  never echo submitted values.

### Families
- Multiple families per user. Card list shows name, member initials, count and names, a settings gear
  and a chevron.
- Create (name only), rename (admin only), member list, remove member (admin), leave.
- Invitations: random token stored hashed, 24h expiry, single-use, revocable. Joining is atomic
  (row lock). The admin can list active invitations.
- Departure guards (409 with explanation): last admin, banker, bound depositor, note owner.
- Module enable/disable per family (admin). A disabled module returns 403 `module_disabled` and its
  data is kept.
- Family Home: member avatars plus enabled module cards with permission-aware summaries.

### Family Notes
- Create dialog has **only** title and content. Defaults: general, undated, private, non-periodic.
- Inline card controls with optimistic PATCH and rollback toast: category picker (16 icons),
  private/shared toggle, date picker (clear only when non-periodic), repeat toggle (faded when off),
  and a cycle picker shown as text when on.
- Owner-only edit, share and delete. Shared notes from others are read-only with disabled controls.
  The dialog opens read-only. Delete asks for confirmation.
- Background colour from days until the effective date (Asia/Taipei). No stored colour.
- Recurrence: anchor stored, effective date derived on read with O(1) arithmetic. Month-end and leap-day
  clamping. Disabling keeps the displayed date. Changing the cycle re-anchors on the effective date.
- Server-side search (escaped LIKE) and filters (share status, category, periodic/once, expired).
  Sort: upcoming ascending, undated, expired descending, id tie-break.

### Family Bank
- One bank per family, created by an admin with explicit confirmation. The creator is the permanent
  banker. Other admins get no access.
- Accounts: an existing member or an unbound label, rate (default 5%), TWD only, optional earlier
  opening date. Binding an unbound account later keeps its ID and history. Rebinding is blocked.
- Transactions: deposit, withdrawal and interest (manual), with optional memo and date (no future
  dates, nothing before opening). `NUMERIC(18,2)` with `Decimal`. Money is passed as JSON strings.
  Excess precision and non-strings are rejected.
- Writes are serialized with `SELECT … FOR UPDATE` on the account row. The whole chronological ledger
  is re-validated so that no running balance goes below 0, which also covers backdated entries.
- Idempotency key per account: a retry returns the original (200). Reusing a key with a different
  payload returns 409.
- Reversal: once only, reason required, same effective date, linked entry, rejected if it would
  overdraw. Original and reversal both stay visible. Cumulative interest is net of reversals.
- Rate history with effective dates. The current rate is the latest one on or before today.
- Ledger is shown newest first and paginated. Running balances are computed before pagination.
- A small balance chart is derived from real end-of-day ledger balances.
- Depositors see only their own bound accounts, read-only, with no write controls. A single account
  opens directly. Members without an account see no account data.

### UI
- Traditional Chinese. Card grid: 1 column below 360px, 2 on phones, 3 on tablets, 4 on desktop.
- Icon buttons have aria-labels and tooltips. Dialogs are real Radix modals (focus trap, Escape, focus
  return) with inline validation.
- Loading, empty and error states with retry. Toast notices for inline-save failures.
- Protected routes. A 401 anywhere returns the user to `/login`. Browser back works.

## 2. Test results (executed 2026-11-27)

| Suite | Where | Result |
|---|---|---|
| Backend pytest (unit + API integration on real PostgreSQL 16, separate tmpfs DB) | `docker compose -f compose.test.yaml run --rm backend-test` | **84 passed** |
| Frontend Vitest | local Node 24 and the `node:22-alpine` container after `npm ci` | **39 passed** |
| Frontend `tsc --noEmit` + `vite build` | local and inside `Dockerfile.frontend` | **pass** |
| `docker compose config --quiet` | test host | **pass** |
| `docker compose up -d --build --wait` | test host | **all 3 services healthy**. Migration `0001` applied on first start |
| Playwright E2E, two users (Chromium desktop 1280×800 + iPhone 13 emulation) | `sh e2e/run-e2e.sh` (isolated stack) | **1 passed** (≈9 s, ~60 assertions) |
| Persistence after E2E, `restart`, `up --force-recreate`, `down` + `up` | `e2e/persistence-check.mjs` | **4/4 PASS** |
| Backup (`pg_dump -Fc`) and restore into a separate empty DB | test host | **pass** (alembic `0001`, 12 tables) |
| Network exposure from another machine | curl / TCP | 8080 serves the app. **5432 and 8000 are not reachable**. Anonymous `/api/families` returns 401. Security headers present |

Backend coverage of the required scenarios: register/login/logout, session revocation and replay,
CSRF (missing/forged/foreign origin/cross-site), rate limiting, generic errors, cross-family IDOR
(families, notes, bank accounts), private vs shared notes, non-owner writes, module disable,
invitation single-use/revoke/expiry, last-admin and data-owner departure guards, recurrence (month end,
leap year, today until midnight, overdue, toggle, no-date, cycle change, large gaps), bank creation
rules, family admin without banker rights cannot read ledgers, depositor cannot
POST/PATCH/reverse/rate/bind, unbound accounts hidden, invalid amounts (numbers, 3 decimals,
negative, zero, exponent, overflow), decimal accuracy, overdraft, backdated overdraft, idempotent
retry and mismatch, **8 concurrent withdrawals (exactly 3 succeed, balance 10.00)**, **6 concurrent
duplicate submissions (1 created + 5 replays)**, reversal rules, rate history, pagination with running
balances, migration/model parity.

E2E covers registration, family creation, invitation and joining, invitation reuse rejected,
create/edit/share/recur/search/filter/delete notes, card colour, a second user's read-only view,
private-note isolation, bank creation confirmation, account creation, deposit/withdrawal/interest
(balance 752.60), overdraft preview, reversal (749.50), depositor read-only view plus direct API write
attempts (403), family switching and isolation (404), browser back, logout and protected-route
redirect, and no horizontal scroll at mobile width.

## 3. Test host deployment

The production stack is running on the test host at **http://172.17.32.17:8080** with an empty
database. `BIND_ADDRESS=0.0.0.0`, `APP_ORIGIN=http://172.17.32.17:8080,http://localhost:8080`,
`COOKIE_SECURE=false`, and random secrets in `/root/familyhub/.env` (mode 600). This is plain HTTP and
is meant only for the internal test network. E2E data was written only to the separate
`familyhub-e2e` project, which was removed afterwards.

## 4. Known issues and limitations

- **No admin-promotion API** (none in the SPEC REST list). The family creator stays the only admin and
  therefore cannot leave (last-admin rule). A second admin can only be set in the DB.
- The login rate limiter is in memory (single uvicorn worker). It resets on backend restart and must be
  replaced by a shared store if the backend is ever scaled out.
- No password change or reset (not in MVP).
- Notes are not paginated. Sorting and expired-filtering happen in Python after the SQL query. The ledger
  view computes running balances over the full ledger per request. Both are fine at family scale (O(n)).
- The transaction dialog previews only the final balance. Backdated overdrafts are caught by the server
  (409) and shown in the dialog.
- HTTPS was **not** tested (no domain or certificate in the test environment). The configuration is
  documented.
- The production restore path (drop + restore) is documented but was **not** executed. Restore into a
  separate database was verified.
- Browser testing used Chromium only (desktop and iPhone 13 emulation). Real Safari/Firefox/mobile
  devices are untested.
- `/api/docs` (OpenAPI UI) is publicly reachable. It contains no secrets.
- Frontend ships a single 408 kB JS chunk (131 kB gzip).
- pytest shows a deprecation warning from Starlette's TestClient (anyio alias). It is harmless.

## 5. Remaining work / possible next steps (outside the agreed MVP)

- Member role management (promote/demote admin) and ownership transfer, to relax the departure guards.
- Automatic interest calculation once the policy is confirmed (MVP is manual only by design).
- Password change and reset, session list and "log out other devices".
- Code-splitting per route and a real-device accessibility pass.
