from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.api.errors import api_error
from app.db import get_db
from app.models import BusinessProfile, Site, User
from app.schemas.business import (
    BusinessProfileOut,
    BusinessProfilePut,
    ConversionDefinitionsOut,
    ConversionDefinitionsPut,
    MoneyPageItem,
    MoneyPagesOut,
    MoneyPagesPut,
)
from app.services.site_config import (
    CurrencyMismatchError,
    SiteConfigError,
    latest_config_version,
    load_live_business_profile,
    load_live_conversion_definitions,
    load_live_money_pages,
    save_partial_site_config,
)

router = APIRouter(prefix="/sites/{site_id}", tags=["business"])


def _get_site_or_404(db: Session, site_id: uuid.UUID) -> Site:
    site = db.get(Site, site_id)
    if site is None:
        raise api_error("not_found", "Site not found", 404)
    return site


def _config_error(exc: Exception) -> None:
    if isinstance(exc, CurrencyMismatchError):
        raise api_error("validation_error", str(exc), 422) from exc
    if isinstance(exc, SiteConfigError):
        raise api_error("validation_error", str(exc), 422) from exc
    raise exc


@router.get("/business-profile", response_model=BusinessProfileOut)
def get_business_profile(
    site_id: uuid.UUID,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BusinessProfileOut:
    _get_site_or_404(db, site_id)
    row = db.scalar(select(BusinessProfile).where(BusinessProfile.site_id == site_id))
    cfg = latest_config_version(db, site_id=site_id)
    return BusinessProfileOut(
        profile_json=dict(row.profile_json) if row is not None else {},
        updated_at=row.updated_at if row is not None else None,
        config_version=cfg.version if cfg is not None else None,
    )


@router.put("/business-profile", response_model=BusinessProfileOut)
def put_business_profile(
    site_id: uuid.UUID,
    body: BusinessProfilePut,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BusinessProfileOut:
    _get_site_or_404(db, site_id)
    try:
        cfg = save_partial_site_config(
            db, site_id=site_id, business_profile=dict(body.profile_json)
        )
        db.commit()
    except (CurrencyMismatchError, SiteConfigError) as exc:
        db.rollback()
        _config_error(exc)
        raise
    row = db.scalar(select(BusinessProfile).where(BusinessProfile.site_id == site_id))
    return BusinessProfileOut(
        profile_json=load_live_business_profile(db, site_id=site_id),
        updated_at=row.updated_at if row is not None else None,
        config_version=cfg.version,
    )


@router.get("/money-pages", response_model=MoneyPagesOut)
def get_money_pages(
    site_id: uuid.UUID,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MoneyPagesOut:
    _get_site_or_404(db, site_id)
    cfg = latest_config_version(db, site_id=site_id)
    items = [
        MoneyPageItem(
            raw_url=p["raw_url"],
            category=p["category"],
            notes=p.get("notes"),
            url_identity_id=(
                uuid.UUID(p["url_identity_id"]) if p.get("url_identity_id") else None
            ),
        )
        for p in load_live_money_pages(db, site_id=site_id)
    ]
    return MoneyPagesOut(
        items=items,
        config_version=cfg.version if cfg is not None else None,
    )


@router.put("/money-pages", response_model=MoneyPagesOut)
def put_money_pages(
    site_id: uuid.UUID,
    body: MoneyPagesPut,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MoneyPagesOut:
    _get_site_or_404(db, site_id)
    pages = [
        {
            "raw_url": item.raw_url,
            "category": item.category,
            "notes": item.notes,
            "url_identity_id": str(item.url_identity_id) if item.url_identity_id else None,
        }
        for item in body.items
    ]
    try:
        cfg = save_partial_site_config(db, site_id=site_id, money_pages=pages)
        db.commit()
    except (CurrencyMismatchError, SiteConfigError) as exc:
        db.rollback()
        _config_error(exc)
        raise
    return MoneyPagesOut(
        items=[
            MoneyPageItem(
                raw_url=p["raw_url"],
                category=p["category"],
                notes=p.get("notes"),
                url_identity_id=(
                    uuid.UUID(p["url_identity_id"]) if p.get("url_identity_id") else None
                ),
            )
            for p in load_live_money_pages(db, site_id=site_id)
        ],
        config_version=cfg.version,
    )


@router.get("/conversion-definitions", response_model=ConversionDefinitionsOut)
def get_conversion_definitions(
    site_id: uuid.UUID,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ConversionDefinitionsOut:
    _get_site_or_404(db, site_id)
    cfg = latest_config_version(db, site_id=site_id)
    return ConversionDefinitionsOut(
        items=load_live_conversion_definitions(db, site_id=site_id),
        config_version=cfg.version if cfg is not None else None,
    )


@router.put("/conversion-definitions", response_model=ConversionDefinitionsOut)
def put_conversion_definitions(
    site_id: uuid.UUID,
    body: ConversionDefinitionsPut,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ConversionDefinitionsOut:
    _get_site_or_404(db, site_id)
    try:
        cfg = save_partial_site_config(
            db, site_id=site_id, conversion_definitions=list(body.items)
        )
        db.commit()
    except (CurrencyMismatchError, SiteConfigError) as exc:
        db.rollback()
        _config_error(exc)
        raise
    return ConversionDefinitionsOut(
        items=load_live_conversion_definitions(db, site_id=site_id),
        config_version=cfg.version,
    )
