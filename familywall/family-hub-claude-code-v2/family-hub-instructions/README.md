# Family Hub

A private web app for families: **Family Notes** (card-based sticky notes with dates, sharing and
recurrence), **Family Bank** (virtual savings ledger with banker / depositor roles) and
**Family Location** (opt-in last-reported location on a map). Registration is protected by a Canvas
game and email verification.
Traditional Chinese UI, Asia/Taipei business dates.

| Layer | Stack |
|---|---|
| Frontend | React 18, TypeScript, Vite 6, Tailwind CSS 3, shadcn-style Radix components, Lucide icons, React Router 6, TanStack Query 5 |
| Backend | Python 3.12, FastAPI, Pydantic 2, SQLAlchemy 2, Alembic, Argon2id |
| Database | PostgreSQL 16 |
| Delivery | Nginx (static SPA + `/api` reverse proxy), Docker Compose |

Architecture: modular monolith. Notes and Bank are independent modules
(`backend/app/services/{notes,bank}.py`, `frontend/src/features/{notes,bank}`) that share only
auth, family membership and the module registry (`backend/app/modules/registry.py`,
`frontend/src/modules/registry.tsx`). See `IMPLEMENTATION_PLAN.md` for design decisions and
`IMPLEMENTATION_STATUS.md` for verified results.

```
compose.yaml            production stack: db, backend, frontend (only frontend publishes a port)
compose.test.yaml       backend tests against a separate, ephemeral (tmpfs) database
Dockerfile.backend      build context ./backend   (runs `alembic upgrade head` then uvicorn)
Dockerfile.frontend     build context ./frontend  (npm ci + vite build, served by nginx)
backend/                app/{api,core,models,schemas,services,repositories,modules}, alembic/, tests/
frontend/               src/{components,features,modules,pages,services,types,utils}, nginx.conf
e2e/                    Playwright two-user smoke test + persistence check (isolated stack)
```

## 0. One-command deployment (`deploy/`)

Copy the project folder to a Linux host with Docker + Compose v2, then:

```sh
# public HTTPS with automatic certificate (root, Debian/Ubuntu; installs and configures Caddy)
sh deploy/deploy.sh --origin https://family.example.com --interest-month 2026-12 --caddy

# under a sub-path, with the domain's home page redirected to another site
sh deploy/deploy.sh --origin https://kyotozuiryu.com --base-path /familywall --home-redirect https://dybjtec.com/ --caddy

# behind your own HTTPS reverse proxy (see deploy/Caddyfile.example)
sh deploy/deploy.sh --origin https://family.example.com --interest-month 2026-12

# plain HTTP on a home/test LAN
sh deploy/deploy.sh --origin http://192.168.1.20:8080 --lan
```

* **First run:** creates `.env` with random secrets. With no SMTP configured it sets up
  Canvas-game-only registration: it copies `deploy/registration.local.example.yaml` →
  `registration.local.yaml` and `deploy/compose.override.example.yaml` → `compose.override.yaml`.
  It then builds and starts the stack and checks its health.
* **Later runs (upgrades):** the existing `.env` and its secrets are kept. A verified database backup
  goes to `backups/` before anything is rebuilt.
* **Moving to a new host:** `--restore familyhub-….dump` imports a dump into a **new, empty**
  database. It refuses to run if the database already has data.
* **HTTPS (`--caddy`, or `sh deploy/caddy.sh` on its own after a deploy):**
  * It checks first and changes nothing if a check fails:
    * the origin is `https://<domain>`, a name rather than an IP address, with no port
    * the domain resolves in DNS
    * the script runs as root on Debian/Ubuntu
    * ports 80 and 443 are free or already used by Caddy
  * Then it installs Caddy from Caddy's official package repository and writes `/etc/caddy/Caddyfile`.
    That file proxies the domain to `127.0.0.1:<port>`, and `www.<domain>` redirects to `<domain>` when
    it points to the same address.
  * It starts Caddy and waits until `https://<domain>/api/health` answers with a trusted certificate.
  * Caddy obtains and renews the Let's Encrypt certificate itself. Ports 80 and 443 must be open in the
    firewall or cloud security group.
  * An existing Caddyfile is backed up first. A Caddyfile that serves other sites is never changed: the
    script prints the block to add by hand instead.
  * `--caddy` cannot be combined with `--lan`.
* **Options:**
  * `--port N`
  * `--registration canvas|email` (`email` needs `EMAIL_BACKEND=smtp`, `SMTP_HOST`, `EMAIL_FROM` in `.env`)
  * `--interest-month YYYY-MM` or `--no-interest`
  * `--yes` (no confirmation prompt)
  * `--help`
* **Backups at any time:** `sh deploy/backup.sh`. The dump is checked to be readable. Copy the
  files to another machine.
* The script never deletes volumes or data. `compose.override.yaml`, `registration.local.yaml` and
  `backups/` are host-specific and git-ignored.

The manual steps below do the same thing by hand.

## 1. Setup and first start

Only Docker Engine with the Compose v2 plugin is needed on the host. Node.js, Python and PostgreSQL
are not.

```sh
cp .env.example .env
# Set POSTGRES_PASSWORD and SESSION_SECRET to two independent random values:
#   openssl rand -hex 32
chmod 600 .env
docker compose config --quiet          # validates .env and compose.yaml
docker compose up -d --build
docker compose ps                      # all three services should become "healthy"
docker compose logs -f backend         # shows "Running upgrade -> 0001" on first start
```

Open http://localhost:8080, register an account, then create a family. There are no default
accounts and no demo data. The first user of a family becomes its admin.

### Configuration (`.env`)

| Variable | Default | Meaning |
|---|---|---|
| `POSTGRES_DB`, `POSTGRES_USER` | `familyhub` | Database name and user |
| `POSTGRES_PASSWORD` | **required** | Database password |
| `SESSION_SECRET` | **required** (≥ 32 chars) | HMAC key for session and invitation token hashes |
| `BIND_ADDRESS` | `127.0.0.1` | Host interface for the published port. Keep loopback behind a reverse proxy |
| `HTTP_PORT` | `8080` | Host port for the frontend |
| `APP_ORIGIN` | `http://localhost:8080` | Browser origin(s) allowed for state-changing requests (CSRF check). Comma-separated list allowed |
| `APP_BASE_PATH` | empty | Sub-path the app is served under, e.g. `/familywall` (empty = domain root). Built into the frontend, so rebuild after changing it. The reverse proxy must strip the prefix (`deploy/caddy.sh` does). `APP_ORIGIN` stays without a path |
| `HOME_REDIRECT_URL` | empty | Used by `deploy/caddy.sh` with `APP_BASE_PATH`: where the rest of the domain redirects (302). Empty = to the app |
| `COOKIE_SECURE` | `false` | Must be `true` when served over HTTPS |

Optional backend variables (add them under `backend.environment` if needed): `SESSION_TTL_HOURS`
(default 336 = 14 days), `LOGIN_FAIL_LIMIT_USER` (10), `LOGIN_FAIL_LIMIT_IP` (50),
`LOGIN_FAIL_WINDOW_SECONDS` (900), `APP_TIMEZONE` (`Asia/Taipei`).

Never change `SESSION_SECRET` casually. Doing so logs everyone out and invalidates pending
invitation codes.

### Registration security (Canvas game + email verification)

New accounts go through the steps enabled in `backend/config/registration.yaml`:
account details → one random Canvas game → email code → account created. The shipped file enables
both modules and all six games:

```yaml
registration:
  enabled: true
  security_modules: [canvas_game, email_verification]   # remove one to disable it
  canvas_game:
    selection_mode: random
    games: [moving_ball, whack_a_mole, number_sequence, shape_matching, odd_one_out, bubble_pop]
    required_games: 1
    challenge_expiry: 60      # seconds per challenge
    max_attempts: 5           # verification attempts per challenge
  email_verification:
    expiry_seconds: 600
```

* The backend validates the file at startup and **refuses to start** on unknown module/game IDs, an
  empty game list, a missing section for an enabled module or unknown keys. Check
  `docker compose logs backend` if the backend stays unhealthy after editing it.
* The file is baked into the backend image: rebuild (`docker compose up -d --build`) after editing,
  or mount your own file and point `REGISTRATION_CONFIG` at it (add both under `backend:`).
* `enabled: false` closes registration. Existing accounts always keep working.
* Username, password and uniqueness checks always apply. Email addresses are optional when email
  verification is off and are not unique (a parent may register children with the same address).

### Email (required while `email_verification` is enabled)

| Variable | Default | Meaning |
|---|---|---|
| `EMAIL_BACKEND` | empty | `smtp` for real delivery. Empty = not configured: the registration page says so and no new account can be created |
| `EMAIL_FROM` | empty | Sender address, e.g. `Family Hub <noreply@example.com>` |
| `SMTP_HOST`, `SMTP_PORT` | empty, `587` | SMTP server |
| `SMTP_USERNAME`, `SMTP_PASSWORD` | empty | SMTP login (keep only in `.env`, never commit) |
| `SMTP_STARTTLS` / `SMTP_SSL` | `true` / `false` | STARTTLS on 587, or implicit TLS (`SMTP_SSL=true`, usually port 465) |

No email provider is configured or paid for by this project. Codes are 6 digits, valid for
`expiry_seconds`, single-use; resending invalidates the previous code (30 s cooldown, 5 sends per
registration). Codes are never written to the logs.
`EMAIL_BACKEND=file` / `memory` exist only for the automated tests.

### AI foundation (disabled)

There is no AI feature in the UI and no AI endpoint. The backend contains only the provider-independent
cost-control foundation (tested with a mock provider). It stays off unless **all** of these are set:
`AI_ENABLED=true`, prices `AI_INPUT_PRICE_TWD_PER_MTOK` / `AI_OUTPUT_PRICE_TWD_PER_MTOK`, and a
per-user entitlement. Other knobs (all `AI_*`, proposed defaults, not final): `USER_DAILY_LIMIT=10`,
`USER_PER_MINUTE=3`, `FAMILY_DAILY_LIMIT=30`, `MAX_INPUT_TOKENS=1000`, `MAX_OUTPUT_TOKENS=200`,
`GLOBAL_CONCURRENCY=5`, `MAX_RETRIES=1`, `DAILY_BUDGET_TWD=10`, `MONTHLY_BUDGET_TWD=150`,
`KILL_SWITCH=false`. Operator commands (no provider is contacted):

```sh
docker compose exec backend python -m app.ai.cli status
docker compose exec backend python -m app.ai.cli kill-switch on     # emergency stop, takes effect immediately
```

### Family Location

Members can share their **last reported** browser location with one family (off by default, per
family, only by the member themselves; stopping deletes the stored position). Parameters
(environment variables, add under `backend:` to change): `LOCATION_UPDATE_INTERVAL_SECONDS=60`,
`LOCATION_MOVEMENT_THRESHOLD_METERS=50`, `LOCATION_STALE_SECONDS=300`, `LOCATION_POLL_SECONDS=45`,
`LOCATION_MIN_UPDATE_SECONDS=10`, `LOCATION_TILE_URL`, `LOCATION_TILE_ATTRIBUTION`.

* **Browsers only allow geolocation on HTTPS** (or `http://localhost`). On the plain-HTTP LAN setup
  below (`http://<ip>:8080`) the page explains that location cannot be used. Use the HTTPS setup in §2.
* A web page cannot track in the background: a locked phone, another app in front or a closed
  browser stops updates. The map always says "last reported" with capture and update times and marks
  positions older than 5 minutes as possibly stale.
* Map tiles come from OpenStreetMap by default (attribution shown). Their tile usage policy allows
  light use; for heavier or commercial use set `LOCATION_TILE_URL` to a provider you have an agreement
  with. The CSP in `frontend/nginx.conf` allows `https:` images for tiles.

### Family Bank: requests and monthly interest (v0.6)

* **Opening an account**: the opening date and time are recorded by the system (no date field), and
  the balance starts at 0.
* **Bound accounts** (linked to a member's login) move money only through requests:
  * **Deposit**: the depositor requests it. The banker confirms 「確認已收到款項」, and only then is it
    booked.
  * **Withdrawal**: the depositor requests it, and the amount is reserved immediately
    (可用餘額 = 帳面餘額 − 保留金額). The banker confirms 「確認已交付款項」. The depositor confirms
    「確認收到款項」, and only then is it deducted.
  * Before the banker confirms, the depositor may cancel and the banker may reject (with a reason).
    After a withdrawal was delivered it can no longer be cancelled.
* **Unbound accounts** (a child without a login) are recorded directly by the banker
  (「Banker 代記交易」).
* **Automatic monthly interest** is **off by default**. To activate it, set both variables in `.env`
  and run `docker compose up -d`:

  ```
  BANK_INTEREST_AUTO_ENABLED=true
  BANK_INTEREST_FIRST_MONTH=2026-12   # first full month after activation (YYYY-MM)
  ```

  How it works:
  * Every day earns end-of-day balance × that day's annual rate ÷ 365 (366 in leap years). The month
    is summed and rounded half-up to cents once.
  * The interest is posted on the 1st of the next month, after 00:05 Asia/Taipei. If the server was
    down, missed months are posted (oldest first) as soon as it is back, still dated the 1st.
  * Months before `BANK_INTEREST_FIRST_MONTH` are never recalculated.
  * While automatic interest is on, manual interest entries are refused, and settled months can no
    longer be booked into (a reversal of such an entry is booked today).
  * Optional: `BANK_INTEREST_RUN_AFTER` (default `00:05`) and `BANK_INTEREST_CHECK_SECONDS`
    (default `300`). Add them under `backend:` in `compose.yaml` if you need them.
* **Rate changes** take effect today. They are never retroactive, and the depositor is notified.

### Notifications (real-time)

* The bell in the header lists notifications from all modules (currently Family Bank). Notifications
  are stored in PostgreSQL: the user sees them on the next visit even if they were offline. Reading a
  notification never completes a transaction.
* Live updates use one WebSocket per browser tab (`/api/ws`, proxied by nginx). It authenticates with
  the normal session cookie and accepts only origins listed in `APP_ORIGIN`.
* There is no periodic polling. After the connection drops, after the phone or tab comes back to the
  foreground, or after going back online, the app reconnects (with backoff) and re-loads the data.
* Over HTTPS the browser uses `wss://` automatically. A reverse proxy in front must forward WebSocket
  upgrades; see §2.
* Browsers do not deliver anything while the site is closed. Push notifications are not part of this
  release.
* The backend must run as **one** process (the default). With several workers or instances, live
  events would need a shared channel between them (e.g. PostgreSQL `LISTEN/NOTIFY`). That is not
  implemented.
* Notifications are kept indefinitely: no retention policy has been decided yet.

### Remote / LAN testing

* SSH tunnel (keeps the port on loopback): `ssh -L 8080:127.0.0.1:8080 user@host`, then open
  http://localhost:8080.
* Direct LAN access for a test host: set `BIND_ADDRESS=0.0.0.0` and add the URL you type in the
  browser to `APP_ORIGIN`, e.g. `APP_ORIGIN=http://192.0.2.10:8080,http://localhost:8080`.
  This is plain HTTP and is suitable only for an isolated test network.

## 2. HTTPS for real family use

Do not serve logins over plain HTTP on a public network. Put a TLS-terminating reverse proxy in front
of the loopback port:

```
# .env
BIND_ADDRESS=127.0.0.1
APP_ORIGIN=https://family.example.com
COOKIE_SECURE=true
```

Example with Caddy (automatic Let's Encrypt certificates; `sh deploy/caddy.sh` writes this for you):

```
family.example.com {
    reverse_proxy 127.0.0.1:8080
}
```

Example with nginx on the host:

```nginx
server {
    listen 443 ssl http2;
    server_name family.example.com;
    ssl_certificate     /etc/letsencrypt/live/family.example.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/family.example.com/privkey.pem;
    add_header Strict-Transport-Security "max-age=31536000" always;
    location / {
        proxy_pass http://127.0.0.1:8080;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto https;
    }
    # real-time notifications (WebSocket upgrade must be forwarded)
    location = /api/ws {
        proxy_pass http://127.0.0.1:8080;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header Host $host;
        proxy_read_timeout 120s;
    }
}
```

Caddy forwards WebSocket upgrades automatically.

Then run `docker compose up -d` to apply the new `.env`.

Trusted proxy note: the container nginx passes its peer address as `X-Real-IP`. Behind an outer
proxy that address is the proxy itself, so the per-IP login limit covers all clients together. The
per-username limit still applies. To rate-limit by the real client IP, add
`set_real_ip_from <proxy-ip>; real_ip_header X-Forwarded-For;` to `frontend/nginx.conf` and rebuild.

PostgreSQL (5432) and the backend (8000) are never published to the host. They are reachable only
on the internal Compose network.

## 3. Backup

```sh
docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > familyhub-$(date +%F).dump
```

Store backups encrypted and off the host. `docker compose down` keeps the `postgres_data` volume.
**Never run `docker compose down -v`** unless you intend to delete all data.

## 4. Restore

Test restores into a separate, empty database first:

```sh
docker run -d --name fh-restore -e POSTGRES_PASSWORD=tmp postgres:16-alpine
docker cp familyhub-2026-01-01.dump fh-restore:/tmp/f.dump
docker exec fh-restore sh -c 'until pg_isready -U postgres; do sleep 1; done; \
  createdb -U postgres restored && pg_restore -U postgres -d restored --no-owner /tmp/f.dump'
docker exec fh-restore psql -U postgres -d restored -c 'select count(*) from users'
docker rm -f fh-restore
```

To replace production data (destructive: back up first):

```sh
docker compose stop backend frontend
docker compose exec -T db sh -c 'dropdb -U "$POSTGRES_USER" "$POSTGRES_DB" && createdb -U "$POSTGRES_USER" "$POSTGRES_DB"'
docker compose exec -T db sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --no-owner' < familyhub-2026-01-01.dump
docker compose up -d
```

## 5. Upgrade

```sh
docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > pre-upgrade.dump
git pull                                # or copy the new release
docker compose up -d --build            # backend runs `alembic upgrade head` on start
docker compose logs backend | grep -i alembic
```

Migrations are additive and idempotent. Startup never drops or resets data.

Upgrading an MVP installation to the enhancement release applies migrations `0002` (registration
flows, challenges, grants, email codes; nullable `users.email` / `users.email_verified_at`), `0003`
(AI budget/quota tables, empty) and `0004` (family location tables, empty). Existing users, families,
notes and bank data are untouched; existing accounts log in as before. **Before upgrading**, decide on
registration: either configure SMTP (§1 "Email") or remove `email_verification` from
`backend/config/registration.yaml`; otherwise new sign-ups are refused (existing users are not
affected). Notes longer than the new 40/200-unit limits stay as they are; they only need shortening
when their text is edited.

Upgrading to v0.6 applies migration `0005`. It adds three new empty tables: `bank_transaction_requests`,
`bank_interest_settlements` and `notifications`. Existing accounts keep their opening dates, balances,
rates and full transaction history.

After the upgrade, deposits and withdrawals on accounts bound to a member go through requests.
Unbound accounts are still recorded directly. Automatic interest stays off until you set the two
`BANK_INTEREST_*` variables. If a reverse proxy sits in front, make sure it forwards WebSocket
upgrades for `/api/ws` (§2).

## 6. Tests

| Suite | Command (run in the project root) | Notes |
|---|---|---|
| Backend unit and API integration | `docker compose -f compose.test.yaml run --rm backend-test`<br>`docker compose -f compose.test.yaml down -v` | Separate Compose project with a tmpfs database. It refuses to run unless `DB_NAME` ends in `_test`. Uses the in-memory email outbox and a mock AI provider only |
| Frontend unit and component | `cd frontend && npm ci && npm test` (or the same inside `node:22-alpine`) | Vitest + Testing Library (games, registration flow, IME/paste limits, location reporter with a fake geolocation) |
| Frontend type check and build | `cd frontend && npm run build` | `tsc --noEmit` + `vite build` → `dist/` |
| E2E browser flow + persistence | `sh e2e/run-e2e.sh` | Builds an isolated `familyhub-e2e` stack on 127.0.0.1:8081 with `e2e/compose.e2e.yaml` (file email outbox, test registration config), runs Playwright (official container image): the two-user smoke flow (incl. deposit/withdrawal requests with live notifications through nginx), the WebSocket reconnect/offline-recovery test, then one registration per Canvas game with each game enabled alone, then checks data (incl. notifications and open requests) after restart, recreate and down/up, and removes **only** that isolated stack. Screenshots go to `e2e/screenshots/` |

`backend/tests/make_game_fixtures.py` regenerates the game fixture shared by the backend and frontend
tests (`backend/tests/fixtures/games.json`, copy it to `frontend/src/features/registration/games/__fixtures__/`)
after changing any game rule; both test suites then check that the Python and TypeScript rules agree.

## 7. API

All endpoints are under `/api`. Interactive OpenAPI docs: `/api/docs` (schema `/api/openapi.json`).

**External API v1 (proof of concept, v0.7):** `/api/v1/...` with its own schema
(`/api/v1/openapi.json`), Swagger UI (`/api/v1/docs`) and AI instructions (`/api/v1/ai-instructions.md`).
It has **no authentication**, is **off by default** (`EXTERNAL_API_ENABLED=false`, every path returns 503)
and is meant only for the isolated test environment (`sh e2e/api-test-env.sh up`, 127.0.0.1:8082). See
`EXTERNAL_API.md`.

* Auth: session cookie `fh_session` (HttpOnly, SameSite=Lax, Secure when `COOKIE_SECURE=true`).
* CSRF: call `GET /api/auth/csrf` once. Every POST/PATCH/DELETE must send header
  `X-CSRF-Token` equal to the `fh_csrf` cookie, and the `Origin` must be in `APP_ORIGIN`.
* Money values are JSON **strings** with at most 2 decimals (`"1000.00"`). Rates are percent strings
  (`"5"` = 5 %).
* Note `title` ≤ 40 and `content` ≤ 200 weighted units (ASCII 1, other characters 2), checked on
  create and on every text edit (422 otherwise). Metadata-only edits of older, longer notes are allowed.
* Registration: `GET /auth/registration/config` → `POST /auth/registration/start` →
  `POST /auth/challenges` + `POST /auth/challenges/{id}/verify` (raw taps, never a score) →
  `POST /auth/email/send` (+ `/email/resend`) + `POST /auth/email/verify` →
  `POST /auth/register {flow_token, grants}`. The one-step register body is accepted only when no
  security module is enabled.
* Location: `GET /families/{fid}/locations`, `PUT /families/{fid}/location/sharing {enabled}`,
  `PUT /families/{fid}/location/me {latitude, longitude, accuracy, captured_at}` (own position only).
* Bank requests (v0.6): `GET /families/{fid}/bank/requests?status=open|all`,
  `GET|POST /families/{fid}/bank/accounts/{aid}/requests` (`{kind, amount, memo?, idempotency_key}`),
  `POST …/requests/{rid}/banker-confirm`, `…/depositor-confirm`, `…/cancel`, `…/reject {reason}`.
  The server decides every state change; repeated confirmations return the current state without a
  second booking. `POST …/accounts` no longer accepts `opening_date`; direct
  `POST …/transactions` deposits/withdrawals only for unbound accounts (`409 use_request_workflow`
  otherwise); `409 period_closed` / `manual_interest_disabled` once automatic interest is active.
  Account detail adds `reserved_amount`, `available_balance`, `can_request`, `direct_entry_types`,
  `auto_interest`, `settled_through`. Rates: `effective_date` can only be today (`retroactive_rate`).
* Notifications (v0.6): `GET /notifications?limit&unread_only&before=<id>`,
  `GET /notifications/unread-count`, `POST /notifications/{id}/read`, `POST /notifications/read-all`.
* WebSocket (v0.6): `GET /api/ws` (session cookie + allowed `Origin`; server → client JSON events
  `hello`, `notification`, `notifications_changed`, `bank_changed`, `ping`, `session_ended`).
* Errors: `{"detail": "<繁中訊息>", "code": "<machine_code>"}`. Status codes: 401 not logged in, 403
  not allowed, 404 not found or not visible to you, 409 conflict (e.g. `insufficient_balance`,
  `idempotency_mismatch`), 422 validation, 429 too many login attempts.

```sh
# example: banker records a deposit on an UNBOUND account (bound accounts use requests, v0.6)
curl -b cookies -c cookies -H "X-CSRF-Token: $CSRF" -H 'Content-Type: application/json' \
  -d '{"type":"deposit","amount":"100.00","idempotency_key":"9b2f0c3e5a7d4e1f"}' \
  http://localhost:8080/api/families/$FID/bank/accounts/$AID/transactions
```

## 8. Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `docker compose config` says *Set POSTGRES_PASSWORD in .env* | `.env` missing or empty value |
| Backend unhealthy, log shows `SESSION_SECRET` validation error | Secret shorter than 32 characters or not random. Regenerate with `openssl rand -hex 32` |
| Login or saving fails with 「請求來源不被允許」 | The browser URL is not listed in `APP_ORIGIN`. Add it exactly (scheme, host, port) and run `docker compose up -d` |
| Logged out immediately after login over HTTP | `COOKIE_SECURE=true` without HTTPS. Use `false` only for local HTTP testing |
| 「安全驗證失敗」 on every save | Cookies blocked for the site, or the `fh_csrf` cookie was cleared. Reload the page |
| 502 from nginx right after start | Backend still migrating or starting. Wait for `docker compose ps` to show healthy |
| `password authentication failed` after changing `.env` | The DB password is fixed when the volume is first created. Change it back, or `ALTER USER` inside the db container |
| Need logs | `docker compose logs --tail 200 backend` (no passwords, tokens or hashes are logged) |
| Port 8080 already in use | Set `HTTP_PORT` in `.env` |
| Register page: 「系統尚未設定寄信服務」 | `email_verification` is enabled but `EMAIL_BACKEND` is empty. Configure SMTP (§1) or remove the module from `registration.yaml` and rebuild |
| Backend unhealthy after editing `registration.yaml` | The log line `invalid registration config` names the problem (unknown ID, empty game list, missing section) |
| No verification email arrives | `docker compose logs backend` shows `SMTP delivery failed: <ErrorType>` (no addresses or codes are logged). Check `SMTP_*`, port and TLS mode |
| Location page: 「定位需要 HTTPS」 | The site is served over plain HTTP on a LAN address. Use HTTPS (§2) or `http://localhost` |
| Bell never updates live / browser console shows WebSocket errors | A reverse proxy is not forwarding the upgrade for `/api/ws` (§2), or the page URL is not in `APP_ORIGIN` (handshake refused with 403). Data still loads; it refreshes when the page comes back to the foreground |
| Backend unhealthy after enabling automatic interest | `BANK_INTEREST_FIRST_MONTH` missing or not `YYYY-MM` (see `docker compose logs backend`) |
| Banker cannot record a deposit on an account | The account is bound to a member: the member submits a deposit request and the banker confirms it |
| Location shows 「位置可能已過期」 | That member's browser has not reported for more than 5 minutes (phone locked, tab in background or closed). Expected for a web app |

## Changes to the supplied deployment templates

* `compose.yaml`: added a frontend healthcheck. Enhancement release: passes the optional
  `EMAIL_BACKEND`, `EMAIL_FROM` and `SMTP_*` variables to the backend (all default to empty / safe
  values). Ports, volume and existing env names are unchanged.
* `frontend/nginx.conf`: added security headers (CSP, X-Frame-Options, nosniff, Referrer-Policy),
  gzip, long-lived caching for hashed `/assets/`, `no-store` for API responses, `server_tokens off`.
  Enhancement release: CSP `img-src` also allows `https:` (map tiles) and
  `Permissions-Policy: geolocation=(self), camera=(), microphone=()`. v0.6: a
  `location = /api/ws` block proxies WebSocket upgrades (120 s read timeout; heartbeat every 25 s).
* `compose.yaml` v0.6: passes `BANK_INTEREST_AUTO_ENABLED` (default `false`) and
  `BANK_INTEREST_FIRST_MONTH` to the backend.
* `.env.example`: `APP_ORIGIN` accepts a comma-separated list. Enhancement release: email/SMTP
  variables added (empty). v0.6: `BANK_INTEREST_*` added (disabled).
* Added `compose.test.yaml`, `backend/.dockerignore` and `frontend/.dockerignore`. The Dockerfiles are
  unchanged.
