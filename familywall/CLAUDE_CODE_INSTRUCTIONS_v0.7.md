# Claude Code Instructions --- Family Hub v0.7

Read `Family_Hub_Enhancement_SPEC_v0.7.md` and `Family_Hub_Implementation_Roadmap_v0.7.md` in full. Review the existing project instructions, v0.6 SPEC, implementation plan/status, README and source code before making changes.

**For this initial run, execute Phase 0 only. Do not implement application changes yet.** You may update planning/status documentation. Report findings and wait for explicit approval before Phase 1.

## Required Phase 0 output

-   Current architecture and actual v0.6 implementation/deployment status, with evidence.
-   Existing routes, reusable services, authorization and transaction boundaries, database schema, notification/WebSocket and Docker/Nginx configuration.
-   Baseline test results or reasons tests could not be run safely.
-   Proposed external route layout and generated OpenAPI approach, including any path conflicts.
-   Verified target AI client compatibility (especially personal mobile ChatGPT): tool registration, schema import, bearer credential handling, expiry and reauthorization. Distinguish verified facts from assumptions. If unavailable, report the blocker and alternatives; do not implement OAuth or MCP without approval.
-   Proposed security settings UI placement and minimal changes.
-   Proposed migrations, security controls, quota/idempotency design and unresolved decisions requiring approval.
-   Updated IMPLEMENTATION_PLAN.md and IMPLEMENTATION_STATUS.md, including phase gates and test plan.

## Rules for subsequent approved implementation

-   Follow the roadmap phase by phase. Preserve existing v0.6 behavior, data, UI and business rules. Share business logic; do not duplicate or bypass authorization or bank state transitions.
-   External business API is read/create plus explicitly allowed transaction transitions only. No arbitrary update/delete or administration.
-   Use free TOTP; require fresh 2FA for every new opaque 24-hour token; no refresh or sliding expiration. Bind token to user, family and scopes; hash token, encrypt TOTP secret, protect recovery codes and enforce current permissions.
-   Generate external-only OpenAPI and AI instructions. Production target is https://kyotozuiryu.com/; do not assume the target chatbox can consume them.
-   Keep three containers, no Redis, no embedded LLM, no custom chatbox, no paid MFA, no MCP unless separately approved.
-   Treat draft limits and pending decisions as proposals, not approved business rules. Ask before finalizing unresolved requirements. Do not silently broaden scope.
-   Keep external API disabled by default; never expose incomplete endpoints. Use isolated test environment and non-production data. Protect secrets from logs, prompts, URLs and Git.
-   Update implementation status after each phase with changed files, commands, test results, limitations and decisions. Report failures accurately.
-   Do not deploy, replace the existing website, run production migrations, enable production external API, commit or push without explicit user approval. Prepare verified backups and rollback before deployment.

At the end of Phase 0, summarize findings, blockers, decisions needed and recommended next steps. Wait for approval.
