"""External API v1 as a separate FastAPI sub-application, mounted at /api/v1 by app.main.

A separate application means its generated OpenAPI contains ONLY the external operations (the
internal website API never appears in it). Everything under /api/v1 - including the schema, Swagger
UI and the AI instructions - returns 503 while EXTERNAL_API_ENABLED is false.
"""

from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, PlainTextResponse

from app.core.config import Settings, get_settings
from app.core.errors import install_error_handlers
from app.external.api import router

INSTRUCTIONS = Path(__file__).with_name("ai_instructions.md")
DESCRIPTION = """Family Hub external RESTful API — **proof of concept**.

* Identity: there is **no authentication yet**. Every call acts as one fixed test user in one fixed
  family, configured on the server (isolated test environment only). No security scheme is defined
  in this schema because none is implemented.
* Only GET and POST. Notes can be read and created; bank requests can be created and moved through
  the allowed confirmations. Nothing can be edited or deleted.
* Money values are decimal strings (`"100.00"`). Dates are `YYYY-MM-DD` in Asia/Taipei.
* Errors: `{"detail": "...", "code": "..."}` with 404 / 403 / 409 / 422 / 503.
* Usage rules for AI assistants: [`/api/v1/ai-instructions.md`](ai-instructions.md).
"""


def api_base_url(public_base_url: str) -> str:
    """PUBLIC_BASE_URL + '/api/v1', tolerating a value that already ends with /api/v1."""
    base = public_base_url.strip().rstrip("/")
    if base.endswith("/api/v1"):
        base = base[: -len("/api/v1")]
    return base + "/api/v1"


def allowed_hosts(s: Settings) -> set[str]:
    return {h for h in (urlsplit(u).hostname for u in [s.public_base_url, *s.allowed_origins]) if h}


def create_external_app() -> FastAPI:
    s = get_settings()
    ext = FastAPI(
        title="Family Hub External API (PoC)",
        version="0.1.0",
        description=DESCRIPTION,
        openapi_url="/openapi.json",
        docs_url="/docs",
        redoc_url=None,
        servers=[{"url": api_base_url(s.public_base_url), "description": "configured PUBLIC_BASE_URL"}],
        root_path_in_servers=False,
        openapi_tags=[
            {"name": "family", "description": "Caller, family and members"},
            {"name": "notes", "description": "Family Notes: read and create"},
            {"name": "bank", "description": "Family Bank: accounts, transactions, deposit/withdrawal requests"},
            {"name": "notifications", "description": "Notification Center (read-only)"},
            {"name": "meta", "description": "Usage instructions for AI assistants"},
        ],
    )
    install_error_handlers(ext)

    @ext.middleware("http")
    async def _guards(request: Request, call_next):  # noqa: ANN001, ANN202
        settings = get_settings()
        if not settings.external_api_enabled:
            return JSONResponse({"detail": "External API 未啟用", "code": "external_api_disabled"}, status_code=503)
        # DNS-rebinding protection: only the configured host names may be used to reach the API.
        host = (request.headers.get("host") or "").rsplit(":", 1)[0].strip("[]").lower()
        if host not in allowed_hosts(settings):
            return JSONResponse({"detail": "Host 不被允許", "code": "invalid_host"}, status_code=400)
        # Cross-site form posts cannot send application/json without a CORS preflight, so requiring it
        # blocks drive-by POSTs (e.g. a confirm with an empty body) from other web pages.
        if request.method == "POST" and not request.headers.get("content-type", "").lower().startswith("application/json"):
            return JSONResponse(
                {"detail": "POST 必須使用 Content-Type: application/json", "code": "unsupported_media_type"},
                status_code=415,
            )
        return await call_next(request)

    @ext.get("/ai-instructions.md", response_class=PlainTextResponse, operation_id="getAiInstructions",
             tags=["meta"], summary="Usage rules for AI assistants (Markdown)")
    def ai_instructions() -> PlainTextResponse:
        base = api_base_url(get_settings().public_base_url)
        text = INSTRUCTIONS.read_text(encoding="utf-8").replace("{BASE_URL}", base)
        return PlainTextResponse(text, media_type="text/markdown; charset=utf-8")

    ext.include_router(router)
    return ext
