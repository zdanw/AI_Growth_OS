from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.api.errors import api_error
from app.config import get_settings
from app.db import get_db
from app.models import User
from app.security.jwt import create_access_token
from app.security.passwords import verify_password
from app.services.audit import record_audit_event
from app.services.login_throttle import (
    clear_login_failures,
    is_login_blocked,
    record_login_failure,
)

router = APIRouter(prefix="/auth", tags=["auth"])

ALLOWED_LOCALES = frozenset({"zh-CN", "en"})


class LoginRequest(BaseModel):
    email: str
    password: str


class LoginResponse(BaseModel):
    access_token: str


class MeResponse(BaseModel):
    email: str
    locale: str


class MeUpdateRequest(BaseModel):
    locale: str


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _audit_login_failure(
    db: Session, *, email: str, ip: str, blocked: bool
) -> None:
    try:
        record_audit_event(
            db,
            action="auth.login_blocked" if blocked else "auth.login_failed",
            payload={"email": email, "ip": ip},
        )
        db.commit()
    except Exception:  # noqa: BLE001 — auditing must not mask the auth result
        db.rollback()


@router.post("/login", response_model=LoginResponse)
def login(
    body: LoginRequest, request: Request, db: Session = Depends(get_db)
) -> LoginResponse:
    ip = _client_ip(request)
    if is_login_blocked(body.email, ip):
        _audit_login_failure(db, email=body.email, ip=ip, blocked=True)
        raise api_error(
            "too_many_attempts",
            "Too many failed login attempts; try again later",
            429,
        )

    user = db.scalar(select(User).where(User.email == body.email))
    if user is None or not verify_password(body.password, user.password_hash):
        record_login_failure(body.email, ip)
        _audit_login_failure(db, email=body.email, ip=ip, blocked=False)
        raise api_error("invalid_credentials", "Invalid email or password", 401)
    if not user.is_active:
        record_login_failure(body.email, ip)
        _audit_login_failure(db, email=body.email, ip=ip, blocked=False)
        raise api_error("invalid_credentials", "Invalid email or password", 401)

    clear_login_failures(body.email, ip)
    token = create_access_token(user.id, get_settings().jwt_secret_key)
    return LoginResponse(access_token=token)


@router.get("/me", response_model=MeResponse)
def me(current_user: User = Depends(get_current_user)) -> MeResponse:
    return MeResponse(email=current_user.email, locale=current_user.locale)


@router.patch("/me", response_model=MeResponse)
def patch_me(
    body: MeUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> MeResponse:
    if body.locale not in ALLOWED_LOCALES:
        raise api_error(
            "validation_error",
            f"locale must be one of: {', '.join(sorted(ALLOWED_LOCALES))}",
            422,
        )
    current_user.locale = body.locale
    db.add(current_user)
    db.commit()
    db.refresh(current_user)
    return MeResponse(email=current_user.email, locale=current_user.locale)
