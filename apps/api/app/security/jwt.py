from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID

import jwt

ACCESS_TOKEN_EXPIRE_MINUTES = 60 * 24


def create_access_token(user_id: UUID, secret: str) -> str:
    expire = datetime.now(UTC) + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    payload = {"sub": str(user_id), "exp": expire}
    return jwt.encode(payload, secret, algorithm="HS256")


def decode_user_id(token: str, secret: str) -> UUID:
    payload = jwt.decode(token, secret, algorithms=["HS256"])
    return UUID(payload["sub"])