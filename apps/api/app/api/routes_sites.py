from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.api.errors import api_error
from app.db import get_db
from app.models import Site, User
from app.schemas.site import SiteCreate, SiteListResponse, SiteOut, SiteUpdate
from app.services.site_delete import delete_site as delete_site_service
from app.services.url_identity import ensure_default_identity_rules
from app.services.url_relations import ensure_relation_version

router = APIRouter(prefix="/sites", tags=["sites"])

DEFAULT_LIST_LIMIT = 50
MAX_LIST_LIMIT = 200


def _get_site_or_404(db: Session, site_id: uuid.UUID) -> Site:
    site = db.get(Site, site_id)
    if site is None:
        raise api_error("not_found", "Site not found", 404)
    return site


@router.get("", response_model=SiteListResponse)
def list_sites(
    limit: int = DEFAULT_LIST_LIMIT,
    cursor: str | None = None,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SiteListResponse:
    if limit < 1 or limit > MAX_LIST_LIMIT:
        raise api_error(
            "validation_error",
            f"limit must be between 1 and {MAX_LIST_LIMIT}",
            422,
        )

    stmt = select(Site).order_by(Site.id)
    if cursor is not None:
        try:
            cursor_id = uuid.UUID(cursor)
        except ValueError as exc:
            raise api_error("validation_error", "Invalid cursor", 422) from exc
        stmt = stmt.where(Site.id > cursor_id)

    rows = list(db.scalars(stmt.limit(limit + 1)).all())
    next_cursor: str | None = None
    if len(rows) > limit:
        next_cursor = str(rows[limit - 1].id)
        rows = rows[:limit]

    return SiteListResponse(
        items=[SiteOut.model_validate(s) for s in rows],
        next_cursor=next_cursor,
    )


@router.post("", response_model=SiteOut, status_code=status.HTTP_201_CREATED)
def create_site(
    body: SiteCreate,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SiteOut:
    site = Site(
        name=body.name,
        domain=body.domain,
        timezone=body.timezone,
        currency=body.currency.upper(),
        allowed_hosts=list(body.allowed_hosts),
    )
    db.add(site)
    try:
        # Seed relation + identity v1 so LPV manifests stay read-only and
        # Business Profile can save after Google binding without a manual bootstrap.
        db.flush()
        ensure_relation_version(db, site_id=site.id)
        ensure_default_identity_rules(db, site_id=site.id)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise api_error("conflict", "Site domain already exists", 409) from exc
    db.refresh(site)
    return SiteOut.model_validate(site)


@router.get("/{site_id}", response_model=SiteOut)
def get_site(
    site_id: uuid.UUID,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SiteOut:
    site = _get_site_or_404(db, site_id)
    return SiteOut.model_validate(site)


@router.patch("/{site_id}", response_model=SiteOut)
def patch_site(
    site_id: uuid.UUID,
    body: SiteUpdate,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SiteOut:
    site = _get_site_or_404(db, site_id)
    updates = body.model_dump(exclude_unset=True)
    if not updates:
        return SiteOut.model_validate(site)

    if "currency" in updates and updates["currency"] is not None:
        updates["currency"] = updates["currency"].upper()

    for key, value in updates.items():
        setattr(site, key, value)

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise api_error("conflict", "Site domain already exists", 409) from exc
    db.refresh(site)
    return SiteOut.model_validate(site)


@router.delete("/{site_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_site(
    site_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    delete_site_service(
        db,
        site_id=site_id,
        actor_user_id=current_user.id,
    )
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
