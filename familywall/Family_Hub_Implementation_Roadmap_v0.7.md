# Family Hub v0.7 Implementation Roadmap

Follow the companion SPEC. Each phase requires status updates, tests, decisions and limitations. Do not expose unfinished endpoints publicly.

## Phase 0 --- Architecture and compatibility review

Inspect v0.6 source, docs, routes, authentication, business logic, schema, notifications, Docker/Nginx and baseline tests. Verify target mobile AI client tool registration, OpenAPI import, credential handling and expiry/reauthorization. Identify route conflicts and unresolved decisions. Deliver IMPLEMENTATION_PLAN.md and IMPLEMENTATION_STATUS.md with findings. Stop for approval before implementation. No production changes.

## Phase 1 --- Shared business logic

Refactor only as needed to share notes, bank, permissions and notification services. Preserve transaction boundaries, existing behavior and UI. Gate: existing regression tests pass and no data changes.

## Phase 2 --- External RESTful API

Implement versioned routes, request/response models, pagination and structured errors. Reuse authorization and business logic. Gate: isolated tests cover all operations; no arbitrary update/delete; public access remains disabled.

## Phase 3 --- OpenAPI and AI discovery

Generate external-only schema, instructions endpoint and developer docs. Validate operation IDs, descriptions, examples, authentication, errors and server paths. Test import using compatible tooling. Gate: valid schema, no internal routes or secrets, correct production URL.

## Phase 4 --- TOTP

Add migration, encrypted secret storage, enrollment, QR, verification, atomic replay protection, attempt limits, recovery and secure reset/disable. Gate: compatible authenticators, invalid/replayed codes rejected, recovery single use, no secrets logged, login unchanged. Confirm recovery/reset policy before implementation.

## Phase 5 --- Access tokens and authorization

Add token migration, secure generation/hash, 24h fixed expiry, fresh 2FA issuance, user/family/scopes, list/revoke, current membership/role checks and reset revocation. Gate: expired/revoked tokens rejected, no renewal, no cross-family access, no raw token persistence.

## Phase 6 --- Security Settings UI

Add minimal security entry, enrollment/recovery/reset dialogs, create token with family/scopes/TOTP, one-time copy, list/revoke. Gate: complete user workflow; existing business UI unchanged.

## Phase 7 --- Abuse prevention

Implement Nginx and backend limits, persistent atomic quotas, idempotency, bounded audit and kill switch. Confirm proposed limits and retention first. Gate: 429 on limit, concurrent requests cannot bypass quotas, token replacement does not reset quota, duplicate writes/confirmations do not post twice, disable does not affect website. No extra containers.

## Phase 8 --- Integration and security tests

Test enrollment, invalid/replayed TOTP, recovery reuse, unauthorized issuance, expiration/revocation, scope, cross-user/family and private notes, role/membership changes, rate limits, concurrent quota, oversized requests, pagination, idempotency conflicts, kill switch, deposit/withdrawal state machine, reservations, duplicate confirmation, notification persistence and WebSocket delivery. Run existing backend/frontend/E2E tests, typecheck/build, login/registration, family, notes, bank, monthly interest, location, migration and backup/restore tests. Gate: all applicable tests pass; document failures and untested cases. Use isolated data only.

## Phase 9 --- AI integration and deployment

A. Verify actual client registration, credential storage, natural-language note creation, bank queries/requests/confirmation, retry and expiry/reauthorization on mobile. If unsupported, report blocker; do not claim compatibility or add OAuth/MCP without approval.

B. Prepare deployment: verify domain, TLS, WSS, routes, configuration, backups of old site and Family Hub, restore and rollback procedure. Keep external API disabled.

C. Only with explicit approval, deploy to https://kyotozuiryu.com/, replace existing site, migrate and smoke-test existing UI/data/HTTPS/WSS/schema. Enable external API only after separate approval and verify safely. No automatic commit or push.

## Reporting

After each phase record changed files, migration details, commands, test counts/results, decisions, blockers and remaining work. Do not declare complete if client compatibility or tests are unverified.
