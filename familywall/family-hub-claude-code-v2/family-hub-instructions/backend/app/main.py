import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator

from fastapi import Depends, FastAPI
from starlette.concurrency import run_in_threadpool

from app.api import auth, bank, families, health, location, notes, notifications, realtime, registration
from app.api.deps import verify_csrf
from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.core.errors import install_error_handlers
from app.core.registration_config import get_registration_config
from app.external.app import create_external_app
from app.external.context import validate_external_config

# Importing the feature services registers their family hooks (removal guards, summaries) and the
# notification after-commit publisher.
from app.services import bank as _bank_module  # noqa: F401
from app.services import bank_interest
from app.services import location as _location_module  # noqa: F401
from app.services import notes as _notes_module  # noqa: F401
from app.services import notifications as _notifications_module  # noqa: F401

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("app.scheduler")


async def _interest_scheduler() -> None:
    """In-process monthly interest scheduler (no extra container). Every few minutes it settles all
    due account-months; idempotent, so restarts, overlaps and missed runs are harmless."""
    while True:
        try:
            n = await run_in_threadpool(bank_interest.settle_due, get_sessionmaker())
            if n:
                log.info("monthly interest: %d account-month(s) settled", n)
        except Exception:  # noqa: BLE001 - retried on the next tick
            log.exception("monthly interest run failed; retrying later")
        await asyncio.sleep(get_settings().bank_interest_check_seconds)


@contextlib.asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    task = asyncio.create_task(_interest_scheduler()) if bank_interest.auto_enabled() else None
    if task is None:
        log.info("monthly interest settlement is disabled (BANK_INTEREST_AUTO_ENABLED=false)")
    try:
        yield
    finally:
        if task:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task


def create_app() -> FastAPI:
    application = FastAPI(
        title="Family Hub API",
        version="1.1.0",
        description="Family Hub. All state-changing requests need the `X-CSRF-Token` header "
        "matching the `fh_csrf` cookie from `GET /api/auth/csrf`. Money values are decimal strings. "
        "Real-time events: WebSocket `/api/ws` (session cookie + Origin check).",
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
        redoc_url=None,
        lifespan=lifespan,
    )
    get_registration_config()  # fail fast on an invalid registration.yaml
    bank_interest.validate_config()  # fail fast on an invalid interest activation config
    validate_external_config()  # unauthenticated test mode must never run on an HTTPS/production site
    install_error_handlers(application)
    application.include_router(health.router, prefix="/api")
    application.include_router(realtime.router, prefix="/api")  # WebSocket: Origin + session checked inside
    csrf = [Depends(verify_csrf)]
    for router in (
        auth.router, registration.router, families.router, notes.router, bank.router, location.router,
        notifications.router,
    ):
        application.include_router(router, prefix="/api", dependencies=csrf)
    # External API v1 (proof of concept): separate sub-app = separate, external-only OpenAPI.
    # No authentication yet (fixed test identity, isolated test env only); cookies are not used, so
    # website sessions never grant access. Everything returns 503 while EXTERNAL_API_ENABLED=false.
    application.mount("/api/v1", create_external_app())
    return application


app = create_app()
