"""Shared worker helpers for deleted-site no-ops."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.models import Site


def site_missing(db: Session, site_id: uuid.UUID) -> bool:
    return db.get(Site, site_id) is None


def deleted_site_noop(site_id: uuid.UUID | str) -> dict[str, Any]:
    return {
        "status": "noop",
        "reason": "site_deleted",
        "site_id": str(site_id),
    }


__all__ = ["deleted_site_noop", "site_missing"]
