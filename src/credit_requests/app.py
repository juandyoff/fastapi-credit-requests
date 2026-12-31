import logging
import re
import time
import traceback
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from http import HTTPStatus
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError
from starlette.exceptions import HTTPException

from credit_requests.config import Settings
from credit_requests.errors import AppError
from credit_requests.logs import configure_logging, request_id
from credit_requests.policy import Policy
from credit_requests.routes import health, router

log = logging.getLogger(__name__)


def main() -> FastAPI:
    settings = Settings()
    configure_logging(settings.log_level)
    return create_app(settings)


def create_app(settings: Settings) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        yield
        app.state.engine.dispose()

    app = FastAPI(
        title="Credit requests",
        version="1.0.0",
        description="Approval workflow for personal loans in soles, with an audit trail.",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.policy = Policy(settings.analyst_limit, settings.max_payment_to_income)
    app.state.engine = create_engine(
        settings.database_url.get_secret_value(),
        pool_pre_ping=True,
        connect_args={
            "connect_timeout": 3,
            "options": "-c lock_timeout=3000 -c statement_timeout=5000",
        },
    )
    app.include_router(router)
    app.include_router(health)
    app.middleware("http")(trace_request)
    app.add_exception_handler(AppError, on_app_error)
    app.add_exception_handler(RequestValidationError, on_invalid_input)
    app.add_exception_handler(HTTPException, on_http_error)
    app.add_exception_handler(OperationalError, on_database_error)
    return app


async def trace_request(request: Request, call_next):
    received = request.headers.get("X-Request-ID", "")
    current = received if re.fullmatch(r"[A-Za-z0-9-]{1,64}", received) else str(uuid4())
    token = request_id.set(current)
    start = time.perf_counter()
    try:
        try:
            response = await call_next(request)
        except Exception as error:
            # Database messages quote the row, DNI included, so only the type is logged.
            log.error(
                "unexpected error",
                extra={
                    "error": type(error).__name__,
                    "trace": "".join(traceback.format_tb(error.__traceback__)),
                },
            )
            response = problem(500, "INTERNAL_ERROR", "Something failed on our side")
        response.headers["X-Request-ID"] = current
        log.info(
            "request",
            extra={
                "method": request.method,
                "path": request.url.path,
                "status": response.status_code,
                "ms": round((time.perf_counter() - start) * 1000, 1),
            },
        )
        return response
    finally:
        request_id.reset(token)


def problem(status: int, code: str, detail: str, headers: dict | None = None, **extra):
    body = {"title": HTTPStatus(status).phrase, "status": status, "code": code, "detail": detail}
    return JSONResponse(
        body | extra, status, headers=headers, media_type="application/problem+json"
    )


def on_app_error(request: Request, error: AppError) -> JSONResponse:
    headers = {"WWW-Authenticate": "Bearer"} if error.status == 401 else None
    return problem(error.status, error.code, error.detail, headers)


def on_invalid_input(request: Request, error: RequestValidationError) -> JSONResponse:
    # FastAPI's default body echoes the input, which here is personal data.
    errors = [
        {"field": ".".join(str(part) for part in item["loc"][1:]), "message": item["msg"]}
        for item in error.errors()
    ]
    return problem(422, "INVALID_INPUT", "Some fields are not valid", errors=errors)


def on_http_error(request: Request, error: HTTPException) -> JSONResponse:
    code = HTTPStatus(error.status_code).name
    return problem(error.status_code, code, error.detail, error.headers)


def on_database_error(request: Request, error: OperationalError) -> JSONResponse:
    log.error("database unavailable", extra={"error": type(error.orig).__name__})
    return problem(
        503, "TRY_AGAIN", "The database is busy or unavailable; try again", {"Retry-After": "2"}
    )
