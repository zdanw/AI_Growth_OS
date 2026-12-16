import json
import logging
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.routes_auth import router as auth_router
from app.api.routes_agent import router as agent_router
from app.api.routes_backlinks import router as backlinks_router
from app.api.routes_business import router as business_router
from app.api.routes_geo import router as geo_router
from app.api.routes_chat import router as chat_router
from app.api.routes_crawl import router as crawl_router
from app.api.routes_diagnosis import router as diagnosis_router
from app.api.routes_google import fixed_router as google_fixed_router
from app.api.routes_google import router as google_router
from app.api.routes_sites import router as sites_router
from app.api.routes_sync import router as sync_router
from app.api.routes_values import router as values_router
from app.bootstrap import ensure_seed_admin
from app.config import get_settings
from app.db import get_session_factory

log = logging.getLogger("app.http")


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    get_settings()
    ensure_seed_admin()
    yield


app = FastAPI(title="Website Intelligence API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _error_response(
    status_code: int, code: str, message: str, request_id: str | None = None
) -> JSONResponse:
    error: dict[str, str] = {"code": code, "message": message}
    if request_id:
        error["request_id"] = request_id
    return JSONResponse(status_code=status_code, content={"error": error})


def _request_id(request: Request) -> str | None:
    return getattr(request.state, "request_id", None)


@app.middleware("http")
async def request_context(request: Request, call_next):  # type: ignore[no-untyped-def]
    """Attach a request id (honouring inbound X-Request-ID) and log one JSON line."""
    request_id = request.headers.get("x-request-id") or uuid.uuid4().hex
    request.state.request_id = request_id
    started = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        duration_ms = round((time.perf_counter() - started) * 1000, 1)
        log.exception(
            json.dumps(
                {
                    "event": "http_request_error",
                    "request_id": request_id,
                    "method": request.method,
                    "path": request.url.path,
                    "duration_ms": duration_ms,
                }
            )
        )
        raise
    duration_ms = round((time.perf_counter() - started) * 1000, 1)
    response.headers["X-Request-ID"] = request_id
    log.info(
        json.dumps(
            {
                "event": "http_request",
                "request_id": request_id,
                "method": request.method,
                "path": request.url.path,
                "status": response.status_code,
                "duration_ms": duration_ms,
            }
        )
    )
    return response


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(
    request: Request, exc: StarletteHTTPException
) -> JSONResponse:
    if isinstance(exc.detail, dict) and "error" in exc.detail:
        return JSONResponse(status_code=exc.status_code, content=exc.detail)
    return _error_response(
        exc.status_code,
        "http_error",
        str(exc.detail),
        _request_id(request),
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    parts: list[str] = []
    for err in exc.errors()[:5]:
        loc = ".".join(
            str(part)
            for part in err.get("loc", ())
            if part not in ("body", "query", "path", "header")
        )
        msg = str(err.get("msg") or "invalid value")
        parts.append(f"{loc}: {msg}" if loc else msg)
    message = "Request validation failed"
    if parts:
        message = f"{message}: {'; '.join(parts)}"
    return _error_response(422, "validation_error", message, _request_id(request))


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    log.exception(
        "unhandled_exception request_id=%s path=%s",
        _request_id(request),
        request.url.path,
    )
    return _error_response(
        500,
        "internal_error",
        "Internal server error",
        _request_id(request),
    )


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/readyz")
def readyz() -> JSONResponse:
    """Readiness: database and Redis must both answer."""
    settings = get_settings()
    checks: dict[str, str] = {}
    ok = True

    try:
        with get_session_factory()() as db:
            db.execute(text("SELECT 1"))
        checks["database"] = "ok"
    except Exception:  # noqa: BLE001 — readiness reports, never raises
        checks["database"] = "error"
        ok = False

    try:
        import redis

        client = redis.Redis.from_url(
            settings.redis_url,
            socket_connect_timeout=0.5,
            socket_timeout=0.5,
        )
        try:
            client.ping()
        finally:
            client.close()
        checks["redis"] = "ok"
    except Exception:  # noqa: BLE001
        checks["redis"] = "error"
        ok = False

    return JSONResponse(
        status_code=200 if ok else 503,
        content={"status": "ok" if ok else "degraded", "checks": checks},
    )


app.include_router(auth_router, prefix="/api/v1")
# Fixed OAuth callback must register before /sites/{site_id} routes.
app.include_router(google_fixed_router, prefix="/api/v1")
app.include_router(sites_router, prefix="/api/v1")
app.include_router(google_router, prefix="/api/v1")
app.include_router(business_router, prefix="/api/v1")
app.include_router(sync_router, prefix="/api/v1")
app.include_router(crawl_router, prefix="/api/v1")
app.include_router(values_router, prefix="/api/v1")
app.include_router(backlinks_router, prefix="/api/v1")
app.include_router(geo_router, prefix="/api/v1")
app.include_router(diagnosis_router, prefix="/api/v1")
app.include_router(agent_router, prefix="/api/v1")
app.include_router(chat_router, prefix="/api/v1")
