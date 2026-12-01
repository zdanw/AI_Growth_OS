from fastapi import APIRouter, Depends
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


@router.post("/login", response_model=LoginResponse)
def login(body: LoginRequest, db: Session = Depends(get_db)) -> LoginResponse:
    user = db.scalar(select(User).where(User.email == body.email))
    if user is None or not verify_password(body.password, user.password_hash):
        raise api_error("invalid_credentials", "Invalid email or password", 401)
    if not user.is_active:
        raise api_error("invalid_credentials", "Invalid email or password", 401)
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