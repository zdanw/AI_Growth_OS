from __future__ import annotations

import uuid
from datetime import timedelta

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.api.errors import api_error
from app.db import get_db
from app.models import BusinessProfile, Ga4LandingEventDaily, Site, User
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
from app.services.site_time import site_yesterday
from app.services.sync_lock import (
    SyncLockConflict,
    acquire_sync_lock,
    release_sync_lock,
)
from app.workers.enqueue import enqueue_sync_job

router = APIRouter(prefix="/sites/{site_id}", tags=["business"])

# 与 routes_sync.MAX_SYNC_RANGE_DAYS 保持一致（GSC/GA4 历史拉取上限）。
MAX_RESYNC_RANGE_DAYS = 365


async def _enqueue_ga4_resync(db: Session, site_id: uuid.UUID) -> None:
    """Config save bumps the config version; ga4_conversion_daily is materialized
    per version, so enqueue a full-window GA4 resync to fill the new version's
    conversion rows. Best effort: lock conflicts and enqueue failures never
    fail the save itself."""
    site = db.get(Site, site_id)
    if site is None:
        return
    first_day = db.scalar(
        select(func.min(Ga4LandingEventDaily.date)).where(
            Ga4LandingEventDaily.site_id == site_id
        )
    )
    if first_day is None:
        return
    end = site_yesterday(site.timezone)
    if end < first_day:
        return
    start = max(first_day, end - timedelta(days=MAX_RESYNC_RANGE_DAYS - 1))
    try:
        job = acquire_sync_lock(db, site_id=site_id, source="ga4")
    except SyncLockConflict:
        # 已有 GA4 同步在排队/执行中：跳过，避免覆盖进行中的批次。
        db.rollback()
        return
    db.commit()
    try:
        await enqueue_sync_job(
            source="ga4",
            site_id=str(site_id),
            start_date=start,
            end_date=end,
            sync_job_id=str(job.id),
        )
    except Exception as exc:
        release_sync_lock(db, job, status="failed", error=f"enqueue failed: {exc}")
        db.commit()
        print(f"[business-config] GA4 resync enqueue failed: {exc}")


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
async def put_business_profile(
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
    await _enqueue_ga4_resync(db, site_id)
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
async def put_money_pages(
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
    await _enqueue_ga4_resync(db, site_id)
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
async def put_conversion_definitions(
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
    await _enqueue_ga4_resync(db, site_id)
    return ConversionDefinitionsOut(
        items=load_live_conversion_definitions(db, site_id=site_id),
        config_version=cfg.version,
    )
