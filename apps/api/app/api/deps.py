"""Authentication dependency.

Single-admin model: every authenticated user is the instance administrator.
There is no per-user ACL; site isolation is enforced by explicit site_id in
each route path + FK cascades, not by ownership rows. Do not add multi-tenant
permission checks here without a schema change (see README「单管理员模型」).
"""

from __future__ import annotations

import jwt
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.errors import api_error
from app.config import get_settings
from app.db import get_db
from app.models import User
from app.security.jwt import decode_user_id

_bearer = HTTPBearer(auto_error=False)


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
) -> User:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise api_error("unauthorized", "Authentication required", 401)
    secret = get_settings().jwt_secret_key
    try:
        user_id = decode_user_id(credentials.credentials, secret)
    except jwt.PyJWTError:
        raise api_error("unauthorized", "Invalid or expired token", 401) from None

    user = db.scalar(select(User).where(User.id == user_id))
    if user is None or not user.is_active:
        raise api_error("unauthorized", "Invalid or expired token", 401)
    return user