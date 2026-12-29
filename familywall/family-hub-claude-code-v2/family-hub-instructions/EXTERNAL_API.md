# Family Hub External API v1 — proof of concept

> **Proof of concept, not a production API.** There is **no authentication**: every call acts as one
> fixed test user in one fixed family, set in the server configuration. It is **off by default**
> and may only run in an isolated, non-public test environment. Deferred until feasibility is
> verified: TOTP/2FA, access tokens, scopes, OAuth, MCP, rate limits, quotas, audit log.

| | URL (isolated test environment) |
|---|---|
| Swagger UI | http://localhost:8082/api/v1/docs |
| OpenAPI 3.1 schema (generated, external operations only) | http://localhost:8082/api/v1/openapi.json |
| Instructions for AI assistants | http://localhost:8082/api/v1/ai-instructions.md |

Future production base URL: `https://kyotozuiryu.com/familywall/api/v1`. It is **not** deployed there.

## 1. Start the isolated test environment

On the Docker host, in the project folder:

```sh
sh e2e/api-test-env.sh up        # builds and starts project "familyhub-apitest" on 127.0.0.1:8082,
                                 # seeds test data, acts as alice_api (family admin + banker)
sh e2e/api-test-env.sh as bob    # switch identity: alice | bob | carol | eve
sh e2e/api-test-env.sh ids       # print seeded ids (FAMILY_ID, BOB_ACCOUNT_ID, ...)
sh e2e/api-curl-test.sh          # run all curl examples below as a test (34 checks)
sh e2e/api-test-env.sh down      # stop and delete this test project's data
```

**Seeded test data** (non-production; password `api-test-password-1` for logging in to the
website at http://localhost:8082):

| User | Role | Notes |
|---|---|---|
| `alice_api` | admin + banker | — |
| `bob_api` | member | depositor of one account |
| `carol_api` | member | no account |
| `eve_api` | — | another family, for isolation checks |

**From a laptop:** the port is bound to 127.0.0.1, so use an SSH tunnel:
`ssh -L 8082:127.0.0.1:8082 root@<test-host>`, then open http://localhost:8082/api/v1/docs.

### Configuration (backend environment; set by `e2e/compose.apitest.yaml`)

| Variable | Default | Meaning |
|---|---|---|
| `EXTERNAL_API_ENABLED` | `false` | `false` = everything under `/api/v1` returns 503 `external_api_disabled` |
| `EXTERNAL_API_TEST_MODE` | `false` | The only identity mechanism. `false` = business calls return 503 `external_api_not_configured` |
| `EXTERNAL_API_TEST_USER_ID` / `EXTERNAL_API_TEST_FAMILY_ID` | empty | The caller. Must be valid ids, and the user must currently be a member of the family; otherwise 503 (fail closed) |
| `PUBLIC_BASE_URL` | `http://localhost:8080` | Server URL in the OpenAPI schema and in the AI instructions (`…/api/v1` is appended) |

**Guards:**
- The backend **refuses to start** when test mode is on and `PUBLIC_BASE_URL` or `APP_ORIGIN` uses
  HTTPS or the production domain.
- `compose.yaml` does not pass these variables, so a normal deployment cannot enable the API by
  accident.

## 2. Operations

All are GET or POST. Nothing can be updated or deleted. Every rule is enforced by the same service
layer as the website: roles, private notes, family isolation, balance checks, reservations and the
request state machine.

| Method | Path (`/api/v1` + …) | operationId | Who |
|---|---|---|---|
| GET | `/me` | getMe | any member |
| GET | `/family` | getFamily | any member |
| GET | `/family/members` | listFamilyMembers | any member |
| GET | `/notes?q=&category=&share=&task_type=&include_expired=&limit=&offset=` | listNotes | own notes + notes shared by others |
| GET | `/notes/{note_id}` | getNote | same visibility |
| GET | `/categories` | listCategories | any member |
| POST | `/notes` | createNote | any member; **private unless `shared: true`** |
| GET | `/bank/accounts` | listBankAccounts | banker: all; depositor: own |
| GET | `/bank/accounts/{account_id}` | getBankAccount | same |
| GET | `/bank/accounts/{account_id}/transactions?limit=&offset=` | listBankTransactions | same |
| GET | `/bank/requests?status=open\|all&account_id=&limit=` | listBankRequests | same |
| POST | `/bank/deposits` | requestDeposit | depositor of the account |
| POST | `/bank/withdrawals` | requestWithdrawal | depositor of the account (amount is reserved) |
| POST | `/bank/requests/{request_id}/confirm` | confirmBankRequest | banker (deposit received / withdrawal delivered) |
| POST | `/bank/requests/{request_id}/acknowledge` | acknowledgeBankRequest | depositor (withdrawal received) |
| GET | `/notifications?limit=&unread_only=&before=` | listNotifications | own; this family + personal |
| GET | `/notifications/unread-count` | getUnreadNotificationCount | own |
| GET | `/ai-instructions.md` | getAiInstructions | — |

**Errors:** `{"detail": "<message>", "code": "<code>"}`.

| Status | Meaning |
|---|---|
| 404 | missing or not visible |
| 403 | role not allowed |
| 409 | `insufficient_available`, `invalid_transition`, `idempotency_mismatch` |
| 422 | validation |
| 405 | method does not exist |
| 415 | a POST without `Content-Type: application/json` (`unsupported_media_type`) |
| 400 | the Host header is not one of the configured host names (`invalid_host`) |
| 503 | `external_api_disabled` / `external_api_not_configured` |

**Idempotency-Key header** (deposits and withdrawals):
- Retrying with the same key returns the original request (200).
- The same key with a different body returns 409.
- Without the header there is no retry protection.

This reuses the bank's existing per-account duplicate protection. Repeated confirmations never book
twice.

## 3. curl examples

```sh
B=http://localhost:8082/api/v1
eval "$(sh e2e/api-test-env.sh ids)"      # FAMILY_ID, BOB_ACCOUNT_ID, ...

# --- discovery
curl -s $B/openapi.json | head -c 300
curl -s $B/ai-instructions.md

# --- as alice (admin + banker)
sh e2e/api-test-env.sh as alice
curl -s $B/me
curl -s $B/family
curl -s $B/family/members
curl -s $B/categories
curl -s -X POST $B/notes -H 'Content-Type: application/json' \
     -d '{"title":"買牛奶","content":"兩瓶"}'                                   # private (default)
curl -s -X POST $B/notes -H 'Content-Type: application/json' \
     -d '{"title":"倒垃圾","shared":true,"category":"family","event_date":"2030-01-07","recurrence":"weekly"}'
curl -s "$B/notes?q=%E5%9E%83%E5%9C%BE&limit=10"                                 # search "垃圾"
curl -s $B/notes/<note_id>
curl -s $B/bank/accounts
curl -s $B/bank/accounts/$BOB_ACCOUNT_ID

# --- deposit: bob requests, alice confirms receipt
sh e2e/api-test-env.sh as bob
curl -s -X POST $B/bank/deposits -H 'Content-Type: application/json' \
     -H 'Idempotency-Key: dep-20261130-0001' -d '{"amount":"500.00","memo":"壓歲錢"}'
#   -> 201 {"id": "<request_id>", "status": "pending_banker_confirmation", ...}
#   repeating the same command returns the same request with 200
sh e2e/api-test-env.sh as alice
curl -s "$B/bank/requests?status=open"
curl -s -X POST $B/bank/requests/<request_id>/confirm -H 'Content-Type: application/json'                          # -> "completed"

# --- withdrawal: bob requests (reserved), alice delivers, bob acknowledges
sh e2e/api-test-env.sh as bob
curl -s -X POST $B/bank/withdrawals -H 'Content-Type: application/json' \
     -H 'Idempotency-Key: wd-20261130-0001' -d '{"amount":"200.00"}'
sh e2e/api-test-env.sh as alice
curl -s -X POST $B/bank/requests/<request_id>/confirm -H 'Content-Type: application/json'                          # -> "pending_depositor_confirmation"
sh e2e/api-test-env.sh as bob
curl -s -X POST $B/bank/requests/<request_id>/acknowledge -H 'Content-Type: application/json'                      # -> "completed", deducted
curl -s "$B/bank/accounts/$BOB_ACCOUNT_ID/transactions?limit=5"

# --- notifications
curl -s $B/notifications
curl -s $B/notifications/unread-count
```

## 4. Limitations of the proof of concept

- **No authentication or authorization of the caller.** Anyone who can reach the port acts as the
  configured user. Never expose it beyond 127.0.0.1 or an SSH tunnel.
- **Browser attacks are only partly mitigated.** The API uses no cookies.
  - Every POST must be `application/json`, which a plain cross-site form cannot send.
  - Requests whose Host header is not a configured host name are refused (DNS rebinding).
  - It is still unauthenticated: use test data only.
- **No rate limits, quotas, audit log or token handling** (deferred by decision).
- **Retries.** Idempotency covers deposit/withdrawal requests only. Note creation has no retry
  protection.
- **Not exposed:** cancel, reject, reversal, rates, interest, note edits and deletes, location. These
  stay on the website.
- The OpenAPI schema is **OpenAPI 3.1.0**. Some AI clients only accept 3.0.x; this has not been tested.
- **Swagger UI** loads its JavaScript/CSS from the jsDelivr CDN (FastAPI default). Internet access is
  needed to view `/docs`.
