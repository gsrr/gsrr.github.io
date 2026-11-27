# Family Hub — Claude Code implementation instructions

Implement a complete, runnable application in this repository, not merely a design or mockup. Read SPEC.md and the supplied deployment files first. Use Traditional Chinese UI, English identifiers, Asia/Taipei business dates. Do not introduce features outside MVP. Inspect existing files before modifying them. Implement in stages, run tests, fix failures, and document actual results. Never claim tests or deployment passed unless executed. Do not commit secrets. Ask before destructive operations or changes to agreed business rules.

## Deliverables
- React TypeScript Vite frontend, Tailwind CSS, shadcn/ui, Lucide icons, React Router, TanStack Query.
- Python 3.12 FastAPI backend, Pydantic, SQLAlchemy 2, Alembic, PostgreSQL 16.
- Modular monolith; no Redis, Kubernetes, AI, external banking API or notification service.
- Complete source, migrations, tests, README, .env.example, Dockerfiles, compose.yaml, Nginx configuration and .dockerignore files.
- Preserve supplied deployment contract: frontend on host port 8080 by default, same-origin /api, internal backend 8000 and database 5432, persistent database volume. Adapt templates only if necessary and document changes.
- Generate package-lock.json using npm install, pin Python dependencies in requirements.txt, and ensure npm ci and npm run build work. Use Vite default dist output. Backend app.main:app and /api/health must exist.

## Implementation order
1. Scaffold frontend/backend, config, DB migration, health endpoint and Compose build.
2. Implement authentication, family membership and invitations, authorization tests.
3. Implement family cards, module cards, Notes and recurrence tests.
4. Implement Bank ledger, account binding and banker/depositor authorization tests.
5. Complete responsive UI, error/loading/empty states, accessibility, integration tests and README.
6. Run docker compose config, docker compose up -d --build, inspect health/logs, run backend tests against a separate test database, frontend tests/build, and browser smoke tests if browser tooling is available. Report unavailable tooling explicitly. Do not reset production volumes to run tests.

## Definition of done
A fresh checkout with .env configured starts via docker compose up -d --build. A user can register, create a family, invite another user, create/edit notes, create a bank and account, record a deposit/withdrawal/interest, and the invited depositor can read only their own ledger. Data survives container recreation. Authorization is enforced server-side. No mock data in production. README includes setup, backup, restore, upgrade, HTTPS and troubleshooting.

Deployment layout: keep Dockerfile.frontend and Dockerfile.backend at the project root. Compose uses separate frontend/backend build contexts and explicit dockerfile paths. Do not rename them to Dockerfile.
