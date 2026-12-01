"""Shared worker helpers for deleted-site no-ops and site row locking."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Site


def site_missing(db: Session, site_id: uuid.UUID) -> bool:
    return db.get(Site, site_id) is None


def lock_site_or_none(db: Session, site_id: uuid.UUID) -> Site | None:
    """``SELECT … FOR UPDATE`` site row; None if already deleted."""
    return db.scalar(select(Site).where(Site.id == site_id).with_for_update())


def deleted_site_noop(site_id: uuid.UUID | str) -> dict[str, Any]:
    return {
        "status": "noop",
        "reason": "site_deleted",
        "site_id": str(site_id),
    }


__all__ = ["deleted_site_noop", "lock_site_or_none", "site_missing"]
