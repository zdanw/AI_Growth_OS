"""Phase-3 GEO question banks, runs, citation, metrics, findings (M2)."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Header, Query, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.api.errors import api_error
from app.db import get_db
from app.models import Site, User
from app.models.geo import (
    GeoCitationVerificationEvent,
    GeoFinding,
    GeoMetricSnapshot,
    GeoParseJob,
    GeoQuestionBank,
    GeoRawAnswer,
    GeoRun,
)
from app.schemas.geo import (
    GeoAnswerOut,
    GeoAnswerPut,
    GeoBankCreate,
    GeoBankCreateResponse,
    GeoBankOut,
    GeoBankVersionCreate,
    GeoBankVersionOut,
    GeoCitationVerify,
    GeoCloseBody,
    GeoCloseResponse,
    GeoFindingListResponse,
    GeoFindingOut,
    GeoMetricsOut,
    GeoParseJobSummary,
    GeoRunCreate,
    GeoRunCreateResponse,
    GeoRunListResponse,
    GeoRunOut,
    GeoSlotListResponse,
    GeoSlotOut,
    GeoSlotPatch,
)
from app.services.geo_bank import (
    add_draft_version,
    create_bank,
    get_bank,
    get_version,
    publish_version,
)
from app.services.geo_common import GeoError
from app.services.geo_parse import process_queued_parse_jobs, run_parse_job
from app.services.geo_runs import (
    close_run,
    create_run,
    get_run,
    list_slots,
    manual_citation_verify,
    patch_slot_status,
    put_answer,
    slot_counts,
)

router = APIRouter(prefix="/sites/{site_id}", tags=["geo"])


def _get_site_or_404(db: Session, site_id: uuid.UUID) -> Site:
    site = db.get(Site, site_id)
    if site is None:
        raise api_error("not_found", "Site not found", 404)
    return site


def _geo_err(exc: GeoError) -> None:
    raise api_error(exc.code, exc.message, exc.http_status) from exc


def _bank_out(b: GeoQuestionBank) -> GeoBankOut:
    return GeoBankOut(
        id=b.id, name=b.name, created_at=b.created_at, updated_at=b.updated_at
    )


def _version_out(v: Any) -> GeoBankVersionOut:
    return GeoBankVersionOut(
        id=v.id,
        bank_id=v.bank_id,
        version_no=v.version_no,
        status=v.status,
        questions=list(v.questions or []),
        published_at=v.published_at,
        created_at=v.created_at,
    )


# --- Question banks ---


@router.post("/geo/question-banks", response_model=GeoBankCreateResponse, status_code=201)
def create_question_bank(
    site_id: uuid.UUID,
    body: GeoBankCreate,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> GeoBankCreateResponse:
    _get_site_or_404(db, site_id)
    try:
        bank, version = create_bank(
            db,
            site_id=site_id,
            name=body.name,
            questions=[q.model_dump() for q in body.questions],
        )
        db.commit()
    except GeoError as exc:
        db.rollback()
        _geo_err(exc)
    return GeoBankCreateResponse(bank=_bank_out(bank), version=_version_out(version))


@router.get("/geo/question-banks")
def list_question_banks(
    site_id: uuid.UUID,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _get_site_or_404(db, site_id)
    rows = db.scalars(
        select(GeoQuestionBank)
        .where(GeoQuestionBank.site_id == site_id)
        .order_by(GeoQuestionBank.created_at.desc())
    ).all()
    return {"items": [_bank_out(b).model_dump() for b in rows]}


@router.get("/geo/question-banks/{bank_id}", response_model=GeoBankOut)
def get_question_bank(
    site_id: uuid.UUID,
    bank_id: uuid.UUID,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> GeoBankOut:
    _get_site_or_404(db, site_id)
    try:
        return _bank_out(get_bank(db, site_id=site_id, bank_id=bank_id))
    except GeoError as exc:
        _geo_err(exc)
        raise  # pragma: no cover


@router.post(
    "/geo/question-banks/{bank_id}/versions",
    response_model=GeoBankVersionOut,
    status_code=201,
)
def create_bank_version(
    site_id: uuid.UUID,
    bank_id: uuid.UUID,
    body: GeoBankVersionCreate,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> GeoBankVersionOut:
    _get_site_or_404(db, site_id)
    try:
        version = add_draft_version(
            db,
            site_id=site_id,
            bank_id=bank_id,
            questions=[q.model_dump() for q in body.questions],
        )
        db.commit()
    except GeoError as exc:
        db.rollback()
        _geo_err(exc)
    return _version_out(version)


@router.post(
    "/geo/question-bank-versions/{version_id}/publish",
    response_model=GeoBankVersionOut,
)
def publish_bank_version(
    site_id: uuid.UUID,
    version_id: uuid.UUID,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> GeoBankVersionOut:
    _get_site_or_404(db, site_id)
    try:
        version = publish_version(db, site_id=site_id, version_id=version_id)
        db.commit()
    except GeoError as exc:
        db.rollback()
        _geo_err(exc)
    return _version_out(version)


@router.get(
    "/geo/question-bank-versions/{version_id}",
    response_model=GeoBankVersionOut,
)
def get_bank_version(
    site_id: uuid.UUID,
    version_id: uuid.UUID,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> GeoBankVersionOut:
    _get_site_or_404(db, site_id)
    try:
        return _version_out(get_version(db, site_id=site_id, version_id=version_id))
    except GeoError as exc:
        _geo_err(exc)
        raise  # pragma: no cover


# --- Runs ---


def _parse_job_summary(db: Session, *, site_id: uuid.UUID, run_id: uuid.UUID):
    job = db.scalar(
        select(GeoParseJob).where(
            GeoParseJob.site_id == site_id, GeoParseJob.run_id == run_id
        )
    )
    if job is None:
        return None
    return GeoParseJobSummary(
        id=job.id,
        status=job.status,
        attempt_count=job.attempt_count,
        last_error=job.last_error,
    )


def _run_out(db: Session, run: GeoRun, *, with_counts: bool = True) -> GeoRunOut:
    counts = slot_counts(db, site_id=run.site_id, run_id=run.id) if with_counts else None
    return GeoRunOut(
        id=run.id,
        status=run.status,
        completion_status=run.completion_status,
        bank_version_id=run.bank_version_id,
        platforms=list(run.platforms or []),
        expected_slots=run.expected_slots,
        request_fingerprint=run.request_fingerprint,
        closed_at=run.closed_at,
        created_at=run.created_at,
        slot_counts=counts,
        parse_job=_parse_job_summary(db, site_id=run.site_id, run_id=run.id),
    )


@router.post("/geo/runs", response_model=GeoRunCreateResponse)
def create_geo_run(
    site_id: uuid.UUID,
    body: GeoRunCreate,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> GeoRunCreateResponse:
    _get_site_or_404(db, site_id)
    if not (idempotency_key or "").strip():
        raise api_error("idempotency_key_required", "Idempotency-Key required", 422)
    try:
        run, replay = create_run(
            db,
            site_id=site_id,
            bank_version_id=body.bank_version_id,
            platforms=body.platforms,
            idempotency_key=idempotency_key or "",
        )
        db.commit()
    except GeoError as exc:
        db.rollback()
        _geo_err(exc)
    response.status_code = 200 if replay else 201
    return GeoRunCreateResponse(
        run_id=run.id,
        status=run.status,
        expected_slots=run.expected_slots,
        completion_status=run.completion_status,
        request_fingerprint=run.request_fingerprint,
        idempotent_replay=replay,
    )


@router.get("/geo/runs", response_model=GeoRunListResponse)
def list_geo_runs(
    site_id: uuid.UUID,
    status: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    cursor: str | None = Query(default=None),
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> GeoRunListResponse:
    _get_site_or_404(db, site_id)
    q = select(GeoRun).where(GeoRun.site_id == site_id).order_by(GeoRun.created_at.desc())
    if status:
        q = q.where(GeoRun.status == status)
    if cursor:
        try:
            q = q.where(GeoRun.id < uuid.UUID(cursor))
        except ValueError as exc:
            raise api_error("validation_error", "Invalid cursor", 422) from exc
    rows = list(db.scalars(q.limit(limit + 1)).all())
    next_cursor = str(rows[limit].id) if len(rows) > limit else None
    return GeoRunListResponse(
        items=[_run_out(db, r, with_counts=False) for r in rows[:limit]],
        next_cursor=next_cursor,
    )


@router.get("/geo/runs/{run_id}", response_model=GeoRunOut)
def get_geo_run(
    site_id: uuid.UUID,
    run_id: uuid.UUID,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> GeoRunOut:
    _get_site_or_404(db, site_id)
    try:
        run = get_run(db, site_id=site_id, run_id=run_id)
    except GeoError as exc:
        _geo_err(exc)
        raise  # pragma: no cover
    return _run_out(db, run)


@router.get("/geo/runs/{run_id}/slots", response_model=GeoSlotListResponse)
def get_geo_slots(
    site_id: uuid.UUID,
    run_id: uuid.UUID,
    include_answer: bool = Query(default=False),
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> GeoSlotListResponse:
    _get_site_or_404(db, site_id)
    try:
        slots = list_slots(db, site_id=site_id, run_id=run_id)
    except GeoError as exc:
        _geo_err(exc)
        raise  # pragma: no cover
    items: list[GeoSlotOut] = []
    for s in slots:
        answer_payload = None
        if include_answer:
            ans = db.scalar(select(GeoRawAnswer).where(GeoRawAnswer.slot_id == s.id))
            if ans is not None:
                answer_payload = {
                    "id": str(ans.id),
                    "answer_text": ans.answer_text,
                    "cited_urls": ans.cited_urls,
                    "citation_status": ans.citation_status,
                    "citation_list_completeness": ans.citation_list_completeness,
                }
        items.append(
            GeoSlotOut(
                id=s.id,
                question_id=s.question_id,
                platform=s.platform,
                slot_status=s.slot_status,
                status_reason=s.status_reason,
                answer=answer_payload,
            )
        )
    return GeoSlotListResponse(items=items)


@router.put(
    "/geo/runs/{run_id}/slots/{slot_id}/answer",
    response_model=GeoAnswerOut,
)
def put_slot_answer(
    site_id: uuid.UUID,
    run_id: uuid.UUID,
    slot_id: uuid.UUID,
    body: GeoAnswerPut,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> GeoAnswerOut:
    _get_site_or_404(db, site_id)
    try:
        ans = put_answer(
            db,
            site_id=site_id,
            run_id=run_id,
            slot_id=slot_id,
            answer_text=body.answer_text,
            cited_urls=body.cited_urls,
            citation_list_completeness=body.citation_list_completeness,
            actor_user_id=current_user.id,
        )
        db.commit()
    except GeoError as exc:
        db.rollback()
        _geo_err(exc)
    return GeoAnswerOut(
        id=ans.id,
        slot_id=ans.slot_id,
        answer_text=ans.answer_text,
        cited_urls=list(ans.cited_urls or []),
        citation_status=ans.citation_status,
        citation_list_completeness=ans.citation_list_completeness,
        citation_evidence_source=ans.citation_evidence_source,
        parse_status=ans.parse_status,
    )


@router.patch("/geo/runs/{run_id}/slots/{slot_id}", response_model=GeoSlotOut)
def patch_slot(
    site_id: uuid.UUID,
    run_id: uuid.UUID,
    slot_id: uuid.UUID,
    body: GeoSlotPatch,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> GeoSlotOut:
    _get_site_or_404(db, site_id)
    try:
        slot = patch_slot_status(
            db,
            site_id=site_id,
            run_id=run_id,
            slot_id=slot_id,
            slot_status=body.slot_status,
            status_reason=body.status_reason,
            actor_user_id=current_user.id,
        )
        db.commit()
    except GeoError as exc:
        db.rollback()
        _geo_err(exc)
    return GeoSlotOut(
        id=slot.id,
        question_id=slot.question_id,
        platform=slot.platform,
        slot_status=slot.slot_status,
        status_reason=slot.status_reason,
    )


@router.post("/geo/runs/{run_id}/close", response_model=GeoCloseResponse)
def close_geo_run(
    site_id: uuid.UUID,
    run_id: uuid.UUID,
    body: GeoCloseBody,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> GeoCloseResponse:
    _get_site_or_404(db, site_id)
    try:
        run, job = close_run(
            db, site_id=site_id, run_id=run_id, allow_partial=body.allow_partial
        )
        db.commit()
    except GeoError as exc:
        db.rollback()
        _geo_err(exc)
    # Best-effort inline drain; close already committed if parse fails.
    try:
        run_parse_job(db, site_id=site_id, parse_job_id=job.id, worker="api-inline")
        db.commit()
    except Exception:
        db.rollback()
    return GeoCloseResponse(
        run_id=run.id,
        status=run.status,
        completion_status=run.completion_status,
        parse_job_id=job.id,
        parse_job_enqueued=True,
    )


@router.post(
    "/geo/runs/{run_id}/slots/{slot_id}/citation-verify",
    response_model=GeoAnswerOut,
)
def verify_citation(
    site_id: uuid.UUID,
    run_id: uuid.UUID,
    slot_id: uuid.UUID,
    body: GeoCitationVerify,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> GeoAnswerOut:
    _get_site_or_404(db, site_id)
    try:
        ans = manual_citation_verify(
            db,
            site_id=site_id,
            run_id=run_id,
            slot_id=slot_id,
            citation_status=body.citation_status,
            note=body.citation_verification_note,
            actor_user_id=current_user.id,
        )
        db.commit()
    except GeoError as exc:
        db.rollback()
        _geo_err(exc)
    return GeoAnswerOut(
        id=ans.id,
        slot_id=ans.slot_id,
        answer_text=ans.answer_text,
        cited_urls=list(ans.cited_urls or []),
        citation_status=ans.citation_status,
        citation_list_completeness=ans.citation_list_completeness,
        citation_evidence_source=ans.citation_evidence_source,
        parse_status=ans.parse_status,
    )


@router.get("/geo/runs/{run_id}/citation-events")
def list_citation_events(
    site_id: uuid.UUID,
    run_id: uuid.UUID,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _get_site_or_404(db, site_id)
    try:
        get_run(db, site_id=site_id, run_id=run_id)
    except GeoError as exc:
        _geo_err(exc)
    slots = list_slots(db, site_id=site_id, run_id=run_id)
    slot_ids = [s.id for s in slots]
    answers = db.scalars(
        select(GeoRawAnswer).where(GeoRawAnswer.slot_id.in_(slot_ids))
    ).all() if slot_ids else []
    answer_ids = [a.id for a in answers]
    events = []
    if answer_ids:
        events = list(
            db.scalars(
                select(GeoCitationVerificationEvent)
                .where(GeoCitationVerificationEvent.answer_id.in_(answer_ids))
                .order_by(GeoCitationVerificationEvent.created_at)
            ).all()
        )
    return {
        "items": [
            {
                "id": str(e.id),
                "answer_id": str(e.answer_id),
                "previous_status": e.previous_status,
                "new_status": e.new_status,
                "verification_source": e.verification_source,
                "verified_by": str(e.verified_by) if e.verified_by else None,
                "verification_note": e.verification_note,
                "created_at": e.created_at.isoformat(),
            }
            for e in events
        ]
    }


@router.get("/geo/runs/{run_id}/metrics", response_model=GeoMetricsOut)
def get_metrics(
    site_id: uuid.UUID,
    run_id: uuid.UUID,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> GeoMetricsOut:
    _get_site_or_404(db, site_id)
    try:
        get_run(db, site_id=site_id, run_id=run_id)
    except GeoError as exc:
        _geo_err(exc)
    snap = db.scalar(
        select(GeoMetricSnapshot).where(
            GeoMetricSnapshot.site_id == site_id,
            GeoMetricSnapshot.run_id == run_id,
        )
    )
    if snap is None:
        raise api_error("not_found", "Metrics not available yet", 404)
    return GeoMetricsOut(
        run_id=run_id,
        parser_version=snap.parser_version,
        metrics=dict(snap.metrics or {}),
        created_at=snap.created_at,
    )


@router.get("/geo/findings", response_model=GeoFindingListResponse)
def list_geo_findings(
    site_id: uuid.UUID,
    run_id: uuid.UUID | None = Query(default=None),
    rule_id: str | None = Query(default=None),
    status: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    cursor: str | None = Query(default=None),
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> GeoFindingListResponse:
    _get_site_or_404(db, site_id)
    q = (
        select(GeoFinding)
        .where(GeoFinding.site_id == site_id)
        .order_by(GeoFinding.created_at.desc())
    )
    if run_id:
        q = q.where(GeoFinding.run_id == run_id)
    if rule_id:
        q = q.where(GeoFinding.rule_id == rule_id)
    if status:
        q = q.where(GeoFinding.status == status)
    if cursor:
        try:
            q = q.where(GeoFinding.id < uuid.UUID(cursor))
        except ValueError as exc:
            raise api_error("validation_error", "Invalid cursor", 422) from exc
    rows = list(db.scalars(q.limit(limit + 1)).all())
    next_cursor = str(rows[limit].id) if len(rows) > limit else None
    return GeoFindingListResponse(
        items=[
            GeoFindingOut(
                id=f.id,
                run_id=f.run_id,
                rule_id=f.rule_id,
                severity=f.severity,
                title=f.title,
                detail=f.detail,
                evidence=dict(f.evidence or {}),
                status=f.status,
                blocked_reason=f.blocked_reason,
                metric_grade_at_open=f.metric_grade_at_open,
                ruleset_version=f.ruleset_version,
                created_at=f.created_at,
            )
            for f in rows[:limit]
        ],
        next_cursor=next_cursor,
    )


@router.post("/geo/parse-jobs/{parse_job_id}/run")
def run_parse_job_endpoint(
    site_id: uuid.UUID,
    parse_job_id: uuid.UUID,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Manual/ops drain for a queued parse job."""
    _get_site_or_404(db, site_id)
    try:
        job = run_parse_job(
            db, site_id=site_id, parse_job_id=parse_job_id, worker="api-manual"
        )
        db.commit()
    except GeoError as exc:
        db.rollback()
        _geo_err(exc)
    return {"parse_job_id": str(job.id), "status": job.status}


# silence unused import for process helper re-export in tests
_ = process_queued_parse_jobs
