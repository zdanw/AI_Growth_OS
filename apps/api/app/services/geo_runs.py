"""GEO run lifecycle: create (idempotent), slots, answers, close + parse job."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import BusinessProfile, Site
from app.models.geo import (
    GeoCitationVerificationEvent,
    GeoCollectionSlot,
    GeoParseJob,
    GeoQuestionBankVersion,
    GeoRawAnswer,
    GeoRun,
    GeoSlotStatusEvent,
)
from app.services.domain_norm import DomainNormError, normalize_domain
from app.services.geo_common import (
    GEO_PARSER_VERSION,
    GeoError,
    normalize_platforms,
    request_fingerprint,
)

TERMINAL_SLOT = frozenset({"captured", "unavailable", "skipped"})
PARSER_AUTO = GEO_PARSER_VERSION


def _site_registrable(db: Session, site_id: uuid.UUID) -> str | None:
    site = db.get(Site, site_id)
    if site is None:
        return None
    try:
        return normalize_domain(site.domain)
    except DomainNormError:
        return site.domain.lower().strip() or None


def _url_registrable(url: str) -> str | None:
    try:
        host = urlsplit(url if "://" in url else f"https://{url}").hostname or ""
        if not host:
            return None
        return normalize_domain(host)
    except DomainNormError:
        return None


def infer_citation_status(
    *,
    cited_urls: list[str],
    list_completeness: str,
    site_domain: str | None,
) -> tuple[str, str]:
    """Return (citation_status, evidence_source) from cited_urls."""
    if list_completeness not in {"complete", "partial", "unknown"}:
        raise GeoError("validation_error", "invalid citation_list_completeness")
    regs = []
    for u in cited_urls:
        r = _url_registrable(str(u))
        if r:
            regs.append(r)
    if site_domain and site_domain in regs:
        return "confirmed_site", "cited_urls"
    if list_completeness == "complete" and cited_urls is not None:
        # complete list with no site domain → confirmed_none (incl. empty list)
        return "confirmed_none", "cited_urls"
    return "unresolved", "cited_urls"


def create_run(
    db: Session,
    *,
    site_id: uuid.UUID,
    bank_version_id: uuid.UUID,
    platforms: list[Any],
    idempotency_key: str,
) -> tuple[GeoRun, bool]:
    key = (idempotency_key or "").strip()
    if not key:
        raise GeoError("idempotency_key_required", "Idempotency-Key required", 422)

    plats = normalize_platforms(platforms)
    version = db.scalar(
        select(GeoQuestionBankVersion).where(
            GeoQuestionBankVersion.site_id == site_id,
            GeoQuestionBankVersion.id == bank_version_id,
        )
    )
    if version is None:
        raise GeoError("not_found", "Bank version not found", 404)
    if version.status != "published":
        raise GeoError("validation_error", "bank_version must be published")

    questions = list(version.questions or [])
    if not questions:
        raise GeoError("validation_error", "bank version has no questions")

    fp = request_fingerprint(bank_version_id=str(bank_version_id), platforms=plats)

    existing = db.scalar(
        select(GeoRun).where(
            GeoRun.site_id == site_id, GeoRun.idempotency_key == key
        )
    )
    if existing is not None:
        if existing.request_fingerprint != fp:
            raise GeoError(
                "idempotency_key_conflict",
                "Idempotency-Key reused with different request",
                409,
            )
        return existing, True

    expected = len(questions) * len(plats)
    try:
        with db.begin_nested():
            run = GeoRun(
                site_id=site_id,
                bank_version_id=bank_version_id,
                status="open",
                completion_status=None,
                platforms=plats,
                expected_slots=expected,
                idempotency_key=key,
                request_fingerprint=fp,
            )
            db.add(run)
            db.flush()
            for q in questions:
                qid = str(q.get("question_id"))
                for plat in plats:
                    db.add(
                        GeoCollectionSlot(
                            site_id=site_id,
                            run_id=run.id,
                            question_id=qid,
                            platform=plat,
                            slot_status="pending",
                        )
                    )
            db.flush()
            return run, False
    except IntegrityError:
        existing = db.scalar(
            select(GeoRun).where(
                GeoRun.site_id == site_id, GeoRun.idempotency_key == key
            )
        )
        if existing is None:
            raise
        if existing.request_fingerprint != fp:
            raise GeoError(
                "idempotency_key_conflict",
                "Idempotency-Key reused with different request",
                409,
            ) from None
        return existing, True


def get_run(db: Session, *, site_id: uuid.UUID, run_id: uuid.UUID) -> GeoRun:
    run = db.scalar(
        select(GeoRun).where(GeoRun.site_id == site_id, GeoRun.id == run_id)
    )
    if run is None:
        raise GeoError("not_found", "GEO run not found", 404)
    return run


def list_slots(
    db: Session, *, site_id: uuid.UUID, run_id: uuid.UUID
) -> list[GeoCollectionSlot]:
    get_run(db, site_id=site_id, run_id=run_id)
    return list(
        db.scalars(
            select(GeoCollectionSlot)
            .where(
                GeoCollectionSlot.site_id == site_id,
                GeoCollectionSlot.run_id == run_id,
            )
            .order_by(GeoCollectionSlot.question_id, GeoCollectionSlot.platform)
        ).all()
    )


def _require_open_run(db: Session, *, site_id: uuid.UUID, run_id: uuid.UUID) -> GeoRun:
    run = get_run(db, site_id=site_id, run_id=run_id)
    if run.status != "open":
        raise GeoError("run_not_open", "Run is not open", 422)
    return run


def _get_slot(
    db: Session, *, site_id: uuid.UUID, run_id: uuid.UUID, slot_id: uuid.UUID
) -> GeoCollectionSlot:
    slot = db.scalar(
        select(GeoCollectionSlot).where(
            GeoCollectionSlot.site_id == site_id,
            GeoCollectionSlot.run_id == run_id,
            GeoCollectionSlot.id == slot_id,
        )
    )
    if slot is None:
        raise GeoError("not_found", "Slot not found", 404)
    return slot


def patch_slot_status(
    db: Session,
    *,
    site_id: uuid.UUID,
    run_id: uuid.UUID,
    slot_id: uuid.UUID,
    slot_status: str,
    status_reason: str | None,
    actor_user_id: uuid.UUID | None,
) -> GeoCollectionSlot:
    _require_open_run(db, site_id=site_id, run_id=run_id)
    slot = _get_slot(db, site_id=site_id, run_id=run_id, slot_id=slot_id)
    if slot_status not in {"unavailable", "skipped"}:
        raise GeoError("validation_error", "slot_status must be unavailable|skipped")
    if slot.slot_status != "pending":
        raise GeoError(
            "invalid_slot_transition",
            f"cannot transition from {slot.slot_status} to {slot_status}",
        )
    prev = slot.slot_status
    slot.slot_status = slot_status
    slot.status_reason = status_reason
    db.add(
        GeoSlotStatusEvent(
            site_id=site_id,
            slot_id=slot.id,
            from_status=prev,
            to_status=slot_status,
            actor_user_id=actor_user_id,
            reason=status_reason,
        )
    )
    db.flush()
    return slot


def put_answer(
    db: Session,
    *,
    site_id: uuid.UUID,
    run_id: uuid.UUID,
    slot_id: uuid.UUID,
    answer_text: str,
    cited_urls: list[Any] | None,
    citation_list_completeness: str,
    actor_user_id: uuid.UUID | None,
) -> GeoRawAnswer:
    _require_open_run(db, site_id=site_id, run_id=run_id)
    slot = _get_slot(db, site_id=site_id, run_id=run_id, slot_id=slot_id)
    if slot.slot_status != "pending":
        raise GeoError(
            "invalid_slot_transition",
            f"answer only from pending (got {slot.slot_status})",
        )
    existing = db.scalar(
        select(GeoRawAnswer).where(GeoRawAnswer.slot_id == slot_id)
    )
    if existing is not None:
        raise GeoError("write_once", "Answer already captured", 422)

    text = (answer_text or "").strip()
    if not text:
        raise GeoError("validation_error", "answer_text required")
    urls = [str(u).strip() for u in (cited_urls or []) if str(u).strip()]
    completeness = (citation_list_completeness or "unknown").strip()
    site_dom = _site_registrable(db, site_id)
    status, source = infer_citation_status(
        cited_urls=urls, list_completeness=completeness, site_domain=site_dom
    )
    if status == "confirmed_none" and completeness != "complete":
        raise GeoError(
            "validation_error",
            "confirmed_none via cited_urls requires citation_list_completeness=complete",
        )

    prev = slot.slot_status
    slot.slot_status = "captured"
    db.add(
        GeoSlotStatusEvent(
            site_id=site_id,
            slot_id=slot.id,
            from_status=prev,
            to_status="captured",
            actor_user_id=actor_user_id,
            reason=None,
        )
    )
    answer = GeoRawAnswer(
        site_id=site_id,
        slot_id=slot.id,
        answer_text=text,
        cited_urls=urls,
        citation_status=status,
        citation_evidence_source=source,
        citation_list_completeness=completeness,
        citations_verified=False,
        parser_version=PARSER_AUTO,
        parse_status="pending",
    )
    db.add(answer)
    db.flush()
    return answer


def manual_citation_verify(
    db: Session,
    *,
    site_id: uuid.UUID,
    run_id: uuid.UUID,
    slot_id: uuid.UUID,
    citation_status: str,
    note: str,
    actor_user_id: uuid.UUID,
) -> GeoRawAnswer:
    get_run(db, site_id=site_id, run_id=run_id)
    slot = _get_slot(db, site_id=site_id, run_id=run_id, slot_id=slot_id)
    answer = db.scalar(select(GeoRawAnswer).where(GeoRawAnswer.slot_id == slot.id))
    if answer is None:
        raise GeoError("not_found", "Answer not found", 404)
    if citation_status not in {"confirmed_site", "confirmed_none", "unresolved"}:
        raise GeoError("validation_error", "invalid citation_status")
    note_s = (note or "").strip()
    if not note_s:
        raise GeoError("validation_error", "citation_verification_note required")

    prev = answer.citation_status
    now = datetime.now(timezone.utc)
    db.add(
        GeoCitationVerificationEvent(
            site_id=site_id,
            answer_id=answer.id,
            previous_status=prev,
            new_status=citation_status,
            verification_source="manual",
            verified_by=actor_user_id,
            verification_note=note_s,
            parser_version=None,
            list_completeness=answer.citation_list_completeness,
        )
    )
    db.flush()
    answer.citation_status = citation_status
    answer.citation_evidence_source = "manual"
    answer.citations_verified = True
    answer.verified_by = actor_user_id
    answer.citation_verified_at = now
    answer.citation_verification_note = note_s
    db.flush()
    return answer


def close_run(
    db: Session,
    *,
    site_id: uuid.UUID,
    run_id: uuid.UUID,
    allow_partial: bool = False,
) -> tuple[GeoRun, GeoParseJob]:
    run = (
        db.scalar(
            select(GeoRun)
            .where(GeoRun.site_id == site_id, GeoRun.id == run_id)
            .with_for_update()
        )
    )
    if run is None:
        raise GeoError("not_found", "GEO run not found", 404)
    if run.status != "open":
        raise GeoError("run_not_open", "Run is not open", 422)

    slots = list(
        db.scalars(
            select(GeoCollectionSlot).where(
                GeoCollectionSlot.site_id == site_id,
                GeoCollectionSlot.run_id == run_id,
            )
        ).all()
    )
    pending = [s for s in slots if s.slot_status == "pending"]
    if pending and not allow_partial:
        raise GeoError(
            "pending_slots_remain",
            f"{len(pending)} pending slots remain",
            422,
        )

    now = datetime.now(timezone.utc)
    run.status = "closed"
    run.completion_status = "partial" if pending else "complete"
    run.closed_at = now

    existing_job = db.scalar(
        select(GeoParseJob).where(
            GeoParseJob.site_id == site_id, GeoParseJob.run_id == run_id
        )
    )
    if existing_job is not None:
        raise GeoError("validation_error", "parse job already exists for run")

    job = GeoParseJob(
        site_id=site_id,
        run_id=run.id,
        status="queued",
        attempt_count=0,
        max_attempts=3,
    )
    db.add(job)
    db.flush()
    return run, job


def slot_counts(db: Session, *, site_id: uuid.UUID, run_id: uuid.UUID) -> dict[str, int]:
    slots = list_slots(db, site_id=site_id, run_id=run_id)
    out = {"pending": 0, "captured": 0, "unavailable": 0, "skipped": 0, "total": len(slots)}
    for s in slots:
        out[s.slot_status] = out.get(s.slot_status, 0) + 1
    return out


def brand_name(db: Session, *, site_id: uuid.UUID) -> str | None:
    profile = db.scalar(
        select(BusinessProfile).where(BusinessProfile.site_id == site_id)
    )
    if profile is None or not isinstance(profile.profile_json, dict):
        return None
    raw = profile.profile_json
    for key in ("brand_name", "brand", "name"):
        if isinstance(raw.get(key), str) and raw[key].strip():
            return raw[key].strip()
    return None


__all__ = [
    "brand_name",
    "close_run",
    "create_run",
    "get_run",
    "infer_citation_status",
    "list_slots",
    "manual_citation_verify",
    "patch_slot_status",
    "put_answer",
    "slot_counts",
]
