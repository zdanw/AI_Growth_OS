from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.routes_auth import router as auth_router
from app.api.routes_business import router as business_router
from app.api.routes_crawl import router as crawl_router
from app.api.routes_google import fixed_router as google_fixed_router
from app.api.routes_google import router as google_router
from app.api.routes_sites import router as sites_router
from app.api.routes_sync import router as sync_router
from app.api.routes_values import router as values_router
from app.bootstrap import ensure_seed_admin
from app.config import get_settings


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    get_settings()
    ensure_seed_admin()
    yield


app = FastAPI(title="Website Intelligence API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(HTTPException)
async def http_exception_handler(_request: Request, exc: HTTPException) -> JSONResponse:
    if isinstance(exc.detail, dict) and "error" in exc.detail:
        return JSONResponse(status_code=exc.status_code, content=exc.detail)
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


app.include_router(auth_router, prefix="/api/v1")
# Fixed OAuth callback must register before /sites/{site_id} routes.
app.include_router(google_fixed_router, prefix="/api/v1")
app.include_router(sites_router, prefix="/api/v1")
app.include_router(google_router, prefix="/api/v1")
app.include_router(business_router, prefix="/api/v1")
app.include_router(sync_router, prefix="/api/v1")
app.include_router(crawl_router, prefix="/api/v1")
app.include_router(values_router, prefix="/api/v1")