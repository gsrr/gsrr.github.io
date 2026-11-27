from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException


class AppError(Exception):
    def __init__(self, status: int, code: str, message: str, **extra: object):
        self.status = status
        self.code = code
        self.message = message
        self.extra = extra


def unauthorized(msg: str = "請先登入") -> AppError:
    return AppError(401, "unauthenticated", msg)


def forbidden(msg: str = "沒有權限執行此操作") -> AppError:
    return AppError(403, "forbidden", msg)


def not_found(msg: str = "找不到資料") -> AppError:
    return AppError(404, "not_found", msg)


def conflict(msg: str, code: str = "conflict") -> AppError:
    return AppError(409, code, msg)


def invalid(msg: str, code: str = "validation_error") -> AppError:
    return AppError(422, code, msg)


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(_: Request, exc: AppError) -> JSONResponse:
        return JSONResponse({**exc.extra, "detail": exc.message, "code": exc.code}, status_code=exc.status)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        # Never echo submitted values (they may contain passwords).
        errors = [
            {"loc": list(e.get("loc", ())), "msg": e.get("msg", ""), "type": e.get("type", "")}
            for e in exc.errors()
        ]
        # Our own validators raise ValueError with a user-facing Traditional Chinese message
        # (never containing the submitted value); surface the first one as the detail.
        detail = "輸入資料格式不正確"
        for e in errors:
            if e["type"] == "value_error" and e["msg"].startswith("Value error, "):
                detail = e["msg"].removeprefix("Value error, ")
                break
        return JSONResponse(
            {"detail": detail, "code": "validation_error", "errors": errors},
            status_code=422,
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        return JSONResponse({"detail": str(exc.detail), "code": "http_error"}, status_code=exc.status_code)
