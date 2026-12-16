"""Phase-3 backlink import + read APIs (M1)."""

from __future__ import annotations

import json
import uuid
from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.api.errors import api_error
from app.db import get_db
from app.models import Site, User
from app.models.backlinks import (
    BacklinkCoverage,
    BacklinkEdge,
    BacklinkPageObservation,
)
from app.schemas.backlinks import (
    BacklinkCoverageListResponse,
    BacklinkCoverageOut,
    BacklinkEdgeListResponse,
    BacklinkEdgeOut,
    BacklinkImportResponse,
    BacklinkOpportunityListResponse,
    BacklinkOpportunityOut,
    BacklinkPageObservationListResponse,
    BacklinkPageObservationOut,
)
from app.services.backlink_import import BacklinkImportError, import_and_publish
from app.services.domain_norm import GSC_AGGREGATE_SENTINEL

router = APIRouter(prefix="/sites/{site_id}/backlinks", tags=["backlinks"])

DEFAULT_LIST_LIMIT = 50
MAX_LIST_LIMIT = 200
R4_EXPORT_KINDS = frozenset({"gsc_linking_sites", "competitor_csv", "manual_csv"})


def _get_site_or_404(db: Session, site_id: uuid.UUID) -> Site:
    site = db.get(Site, site_id)
    if site is None:
        raise api_error("not_found", "Site not found", 404)
    return site


def _parse_scope(raw: str) -> dict[str, Any]:
    try:
        scope = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise api_error("validation_error", "extraction_scope must be JSON", 422) from exc
    if not isinstance(scope, dict):
        raise api_error("validation_error", "extraction_scope must be an object", 422)
    return scope


def _parse_bool(raw: str | bool | None, default: bool = False) -> bool:
    if raw is None:
        return default
    if isinstance(raw, bool):
        return raw
    return str(raw).strip().lower() in {"1", "true", "yes", "on"}


def _parse_date(raw: str | None) -> date | None:
    if raw is None or str(raw).strip() == "":
        return None
    try:
        return date.fromisoformat(str(raw).strip()[:10])
    except ValueError as exc:
        raise api_error(
            "validation_error", f"invalid source_snapshot_date: {raw}", 422
        ) from exc


@router.post("/imports", response_model=BacklinkImportResponse)
async def create_backlink_import(
    site_id: uuid.UUID,
    file: UploadFile = File(...),
    source_provider: str = Form(...),
    export_kind: str = Form(...),
    import_mode: str = Form(...),
    extraction_scope: str = Form(...),
    competitor_key: str | None = Form(default=None),
    force_reimport: str = Form(default="false"),
    source_snapshot_date: str | None = Form(default=None),
    is_sampled: str = Form(default="true"),
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BacklinkImportResponse:
    _get_site_or_404(db, site_id)
    scope = _parse_scope(extraction_scope)
    content = await file.read()
    try:
        job, deduped = import_and_publish(
            db,
            site_id=site_id,
            content=content,
            source_provider=source_provider,
            export_kind=export_kind,
            import_mode=import_mode,
            extraction_scope=scope,
            competitor_key=competitor_key,
            force_reimport=_parse_bool(force_reimport),
            source_snapshot_date=_parse_date(source_snapshot_date),
            is_sampled=_parse_bool(is_sampled, True),
        )
        db.commit()
    except BacklinkImportError as exc:
        db.rollback()
        raise api_error(exc.code, exc.message, exc.http_status) from exc
    except Exception:
        db.rollback()
        raise

    return BacklinkImportResponse(
        job_id=job.id,
        status=job.status,
        generation=job.generation,
        extraction_scope_hash=job.extraction_scope_hash,
        deduped_from_job_id=job.id if deduped else None,
        force_reimport=bool(job.force_reimport),
        competitor_key=job.competitor_key,
        export_kind=job.export_kind,
        source_provider=job.source_provider,
    )


def _resolve_scope_filter(
    db: Session,
    *,
    site_id: uuid.UUID,
    scope_hash: str | None,
    current: bool,
    competitor_key: str,
    source_provider: str | None,
) -> tuple[str, str, str, int] | None:
    """Return (provider, scope_hash, competitor_key, generation) for current head."""
    if current or not scope_hash:
        q = select(BacklinkCoverage).where(
            BacklinkCoverage.site_id == site_id,
            BacklinkCoverage.is_current.is_(True),
            BacklinkCoverage.competitor_key == competitor_key,
        )
        if source_provider:
            q = q.where(BacklinkCoverage.source_provider == source_provider)
        cov = db.scalars(q.order_by(BacklinkCoverage.published_at.desc())).first()
        if cov is None:
            return None
        return (
            cov.source_provider,
            cov.extraction_scope_hash,
            cov.competitor_key,
            cov.generation,
        )
    q = select(BacklinkCoverage).where(
        BacklinkCoverage.site_id == site_id,
        BacklinkCoverage.extraction_scope_hash == scope_hash,
        BacklinkCoverage.competitor_key == competitor_key,
    )
    if source_provider:
        q = q.where(BacklinkCoverage.source_provider == source_provider)
    cov = db.scalars(q.order_by(BacklinkCoverage.is_current.desc())).first()
    if cov is None:
        return None
    return (
        cov.source_provider,
        cov.extraction_scope_hash,
        cov.competitor_key,
        cov.generation,
    )


@router.get("/edges", response_model=BacklinkEdgeListResponse)
def list_backlink_edges(
    site_id: uuid.UUID,
    scope_hash: str | None = Query(default=None),
    current: bool = Query(default=False),
    generation: int | None = Query(default=None),
    export_kind: str | None = Query(default=None),
    competitor_key: str = Query(default=""),
    source_provider: str | None = Query(default=None),
    limit: int = Query(default=DEFAULT_LIST_LIMIT, ge=1, le=MAX_LIST_LIMIT),
    cursor: str | None = Query(default=None),
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BacklinkEdgeListResponse:
    _get_site_or_404(db, site_id)
    resolved = _resolve_scope_filter(
        db,
        site_id=site_id,
        scope_hash=scope_hash,
        current=current or not scope_hash,
        competitor_key=competitor_key,
        source_provider=source_provider,
    )
    if resolved is None:
        return BacklinkEdgeListResponse(items=[], next_cursor=None)
    provider, sh, ck, gen = resolved
    if generation is not None:
        gen = generation

    q = (
        select(BacklinkEdge)
        .where(
            BacklinkEdge.site_id == site_id,
            BacklinkEdge.source_provider == provider,
            BacklinkEdge.extraction_scope_hash == sh,
            BacklinkEdge.competitor_key == ck,
            BacklinkEdge.generation == gen,
        )
        .order_by(BacklinkEdge.id)
    )
    if export_kind:
        q = q.where(BacklinkEdge.export_kind == export_kind)
    if cursor:
        try:
            q = q.where(BacklinkEdge.id > uuid.UUID(cursor))
        except ValueError as exc:
            raise api_error("validation_error", "Invalid cursor", 422) from exc

    rows = list(db.scalars(q.limit(limit + 1)).all())
    next_cursor = str(rows[limit].id) if len(rows) > limit else None
    items = [
        BacklinkEdgeOut(
            id=e.id,
            from_domain=e.from_domain,
            from_domain_raw=e.from_domain_raw,
            domain_norm_version=e.domain_norm_version,
            psl_version=e.psl_version,
            to_url=e.to_url,
            to_url_identity_id=e.to_url_identity_id,
            export_kind=e.export_kind,
            freshness_status=e.freshness_status,
            generation=e.generation,
            source_provider=e.source_provider,
            extraction_scope_hash=e.extraction_scope_hash,
            competitor_key=e.competitor_key,
            last_seen_at_source=e.last_seen_at_source,
            last_observed_at=e.last_observed_at,
        )
        for e in rows[:limit]
    ]
    return BacklinkEdgeListResponse(items=items, next_cursor=next_cursor)


@router.get("/page-observations", response_model=BacklinkPageObservationListResponse)
def list_page_observations(
    site_id: uuid.UUID,
    scope_hash: str | None = Query(default=None),
    current: bool = Query(default=False),
    generation: int | None = Query(default=None),
    competitor_key: str = Query(default=""),
    source_provider: str | None = Query(default=None),
    limit: int = Query(default=DEFAULT_LIST_LIMIT, ge=1, le=MAX_LIST_LIMIT),
    cursor: str | None = Query(default=None),
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BacklinkPageObservationListResponse:
    _get_site_or_404(db, site_id)
    resolved = _resolve_scope_filter(
        db,
        site_id=site_id,
        scope_hash=scope_hash,
        current=current or not scope_hash,
        competitor_key=competitor_key,
        source_provider=source_provider,
    )
    if resolved is None:
        return BacklinkPageObservationListResponse(items=[], next_cursor=None)
    provider, sh, ck, gen = resolved
    if generation is not None:
        gen = generation

    q = (
        select(BacklinkPageObservation)
        .where(
            BacklinkPageObservation.site_id == site_id,
            BacklinkPageObservation.source_provider == provider,
            BacklinkPageObservation.extraction_scope_hash == sh,
            BacklinkPageObservation.competitor_key == ck,
            BacklinkPageObservation.generation == gen,
        )
        .order_by(BacklinkPageObservation.id)
    )
    if cursor:
        try:
            q = q.where(BacklinkPageObservation.id > uuid.UUID(cursor))
        except ValueError as exc:
            raise api_error("validation_error", "Invalid cursor", 422) from exc

    rows = list(db.scalars(q.limit(limit + 1)).all())
    next_cursor = str(rows[limit].id) if len(rows) > limit else None
    items = [
        BacklinkPageObservationOut(
            id=o.id,
            url_identity_id=o.url_identity_id,
            page_observation_status=o.page_observation_status,
            has_linking_sites_sample=o.has_linking_sites_sample,
            referring_domain_count=o.referring_domain_count,
            generation=o.generation,
            source_provider=o.source_provider,
            extraction_scope_hash=o.extraction_scope_hash,
            competitor_key=o.competitor_key,
        )
        for o in rows[:limit]
    ]
    return BacklinkPageObservationListResponse(items=items, next_cursor=next_cursor)


@router.get("/coverage", response_model=BacklinkCoverageListResponse)
def list_coverage(
    site_id: uuid.UUID,
    scope_hash: str | None = Query(default=None),
    current: bool = Query(default=True),
    competitor_key: str | None = Query(default=None),
    source_provider: str | None = Query(default=None),
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BacklinkCoverageListResponse:
    _get_site_or_404(db, site_id)
    q = select(BacklinkCoverage).where(BacklinkCoverage.site_id == site_id)
    if current:
        q = q.where(BacklinkCoverage.is_current.is_(True))
    if scope_hash:
        q = q.where(BacklinkCoverage.extraction_scope_hash == scope_hash)
    if competitor_key is not None:
        q = q.where(BacklinkCoverage.competitor_key == competitor_key)
    if source_provider:
        q = q.where(BacklinkCoverage.source_provider == source_provider)
    rows = list(db.scalars(q.order_by(BacklinkCoverage.published_at.desc())).all())
    return BacklinkCoverageListResponse(
        items=[
            BacklinkCoverageOut(
                id=c.id,
                source_provider=c.source_provider,
                extraction_scope_hash=c.extraction_scope_hash,
                competitor_key=c.competitor_key,
                generation=c.generation,
                export_kind=c.export_kind,
                is_current=c.is_current,
                is_sampled=c.is_sampled,
                source_snapshot_date=c.source_snapshot_date,
                edge_count=c.edge_count,
                page_observation_count=c.page_observation_count,
                published_at=c.published_at,
                import_job_id=c.import_job_id,
            )
            for c in rows
        ]
    )


@router.get("/opportunities", response_model=BacklinkOpportunityListResponse)
def list_opportunities(
    site_id: uuid.UUID,
    competitor_key: str = Query(...),
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BacklinkOpportunityListResponse:
    """Read-only GAP preview (not a finding). Fresh-only sets."""
    _get_site_or_404(db, site_id)
    ck = competitor_key.strip()
    if not ck:
        raise api_error("validation_error", "competitor_key required", 422)

    site_cov = db.scalars(
        select(BacklinkCoverage).where(
            BacklinkCoverage.site_id == site_id,
            BacklinkCoverage.is_current.is_(True),
            BacklinkCoverage.competitor_key == "",
            BacklinkCoverage.export_kind.in_(list(R4_EXPORT_KINDS - {"competitor_csv"})),
        )
    ).first()
    comp_cov = db.scalars(
        select(BacklinkCoverage).where(
            BacklinkCoverage.site_id == site_id,
            BacklinkCoverage.is_current.is_(True),
            BacklinkCoverage.competitor_key == ck,
            BacklinkCoverage.export_kind == "competitor_csv",
        )
    ).first()

    if site_cov is None:
        return BacklinkOpportunityListResponse(
            items=[], blocked_reason="site_linking_sites_missing"
        )
    if comp_cov is None:
        return BacklinkOpportunityListResponse(
            items=[], blocked_reason="competitor_coverage_missing"
        )

    site_edges = list(
        db.scalars(
            select(BacklinkEdge).where(
                BacklinkEdge.site_id == site_id,
                BacklinkEdge.source_provider == site_cov.source_provider,
                BacklinkEdge.extraction_scope_hash == site_cov.extraction_scope_hash,
                BacklinkEdge.competitor_key == "",
                BacklinkEdge.generation == site_cov.generation,
                BacklinkEdge.export_kind.in_(["gsc_linking_sites", "manual_csv"]),
            )
        ).all()
    )
    comp_edges = list(
        db.scalars(
            select(BacklinkEdge).where(
                BacklinkEdge.site_id == site_id,
                BacklinkEdge.source_provider == comp_cov.source_provider,
                BacklinkEdge.extraction_scope_hash == comp_cov.extraction_scope_hash,
                BacklinkEdge.competitor_key == ck,
                BacklinkEdge.generation == comp_cov.generation,
                BacklinkEdge.export_kind == "competitor_csv",
            )
        ).all()
    )

    site_fresh = {
        e.from_domain
        for e in site_edges
        if e.freshness_status == "fresh" and e.from_domain != GSC_AGGREGATE_SENTINEL
    }
    site_unknown_only = bool(site_edges) and all(
        e.freshness_status == "unknown" for e in site_edges
    )
    comp_unknown_only = bool(comp_edges) and all(
        e.freshness_status == "unknown" for e in comp_edges
    )
    if site_unknown_only or comp_unknown_only:
        return BacklinkOpportunityListResponse(
            items=[], blocked_reason="backlink_freshness_unknown"
        )

    comp_fresh_examples: dict[str, str] = {}
    for e in comp_edges:
        if e.freshness_status != "fresh" or e.from_domain == GSC_AGGREGATE_SENTINEL:
            continue
        if e.from_domain not in site_fresh:
            comp_fresh_examples.setdefault(e.from_domain, e.to_url)

    items = [
        BacklinkOpportunityOut(
            competitor_key=ck,
            from_domain=domain,
            competitor_generation=comp_cov.generation,
            site_generation=site_cov.generation,
            site_is_sampled=site_cov.is_sampled,
            freshness_gate="fresh_only",
            example_competitor_to_url=to_url,
        )
        for domain, to_url in sorted(comp_fresh_examples.items())
    ]
    return BacklinkOpportunityListResponse(items=items)
