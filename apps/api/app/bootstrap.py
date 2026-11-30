from sqlalchemy import select

from app.config import get_settings
from app.db import get_session_factory
from app.models import User
from app.security.passwords import hash_password


def ensure_seed_admin() -> None:
    settings = get_settings()
    factory = get_session_factory()
    with factory() as db:
        existing = db.scalar(
            select(User).where(User.email == settings.admin_seed_email)
        )
        if existing is not None:
            return
        db.add(
            User(
                email=settings.admin_seed_email,
                password_hash=hash_password(settings.admin_seed_password),
            )
        )
        db.commit()