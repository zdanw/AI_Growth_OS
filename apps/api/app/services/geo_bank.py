"""GEO question bank create / version / publish."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.geo import GeoQuestionBank, GeoQuestionBankVersion
from app.services.geo_common import GeoError


def _validate_questions(questions: list[Any]) -> list[dict[str, Any]]:
    if not isinstance(questions, list) or not questions:
        raise GeoError("validation_error", "questions must be a non-empty array")
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for i, raw in enumerate(questions):
        if not isinstance(raw, dict):
            raise GeoError("validation_error", f"questions[{i}] must be object")
        qid = str(raw.get("question_id") or "").strip()
        text = str(raw.get("text") or "").strip()
        if not qid or not text:
            raise GeoError(
                "validation_error", "each question requires question_id and text"
            )
        if qid in seen:
            raise GeoError("validation_error", f"duplicate question_id: {qid}")
        seen.add(qid)
        item: dict[str, Any] = {"question_id": qid, "text": text}
        locale = raw.get("locale")
        if locale is not None and str(locale).strip():
            item["locale"] = str(locale).strip()
        out.append(item)
    return out


def create_bank(
    db: Session,
    *,
    site_id: uuid.UUID,
    name: str,
    questions: list[Any],
) -> tuple[GeoQuestionBank, GeoQuestionBankVersion]:
    name = (name or "").strip()
    if not name:
        raise GeoError("validation_error", "name required")
    qs = _validate_questions(questions)
    bank = GeoQuestionBank(site_id=site_id, name=name)
    db.add(bank)
    db.flush()
    version = GeoQuestionBankVersion(
        site_id=site_id,
        bank_id=bank.id,
        version_no=1,
        status="draft",
        questions=qs,
    )
    db.add(version)
    db.flush()
    return bank, version


def add_draft_version(
    db: Session,
    *,
    site_id: uuid.UUID,
    bank_id: uuid.UUID,
    questions: list[Any],
) -> GeoQuestionBankVersion:
    bank = db.scalar(
        select(GeoQuestionBank).where(
            GeoQuestionBank.site_id == site_id, GeoQuestionBank.id == bank_id
        )
    )
    if bank is None:
        raise GeoError("not_found", "Question bank not found", 404)
    qs = _validate_questions(questions)
    max_no = db.scalar(
        select(func.coalesce(func.max(GeoQuestionBankVersion.version_no), 0)).where(
            GeoQuestionBankVersion.site_id == site_id,
            GeoQuestionBankVersion.bank_id == bank_id,
        )
    )
    version = GeoQuestionBankVersion(
        site_id=site_id,
        bank_id=bank_id,
        version_no=int(max_no or 0) + 1,
        status="draft",
        questions=qs,
    )
    db.add(version)
    db.flush()
    return version


def publish_version(
    db: Session,
    *,
    site_id: uuid.UUID,
    version_id: uuid.UUID,
) -> GeoQuestionBankVersion:
    version = db.scalar(
        select(GeoQuestionBankVersion)
        .where(
            GeoQuestionBankVersion.site_id == site_id,
            GeoQuestionBankVersion.id == version_id,
        )
        .with_for_update()
    )
    if version is None:
        raise GeoError("not_found", "Bank version not found", 404)
    if version.status != "draft":
        raise GeoError(
            "validation_error",
            f"only draft can publish (status={version.status})",
        )
    old = db.scalars(
        select(GeoQuestionBankVersion)
        .where(
            GeoQuestionBankVersion.site_id == site_id,
            GeoQuestionBankVersion.bank_id == version.bank_id,
            GeoQuestionBankVersion.status == "published",
        )
        .with_for_update()
    ).all()
    now = datetime.now(timezone.utc)
    for row in old:
        row.status = "superseded"
    version.status = "published"
    version.published_at = now
    db.flush()
    return version


def get_bank(db: Session, *, site_id: uuid.UUID, bank_id: uuid.UUID) -> GeoQuestionBank:
    bank = db.scalar(
        select(GeoQuestionBank).where(
            GeoQuestionBank.site_id == site_id, GeoQuestionBank.id == bank_id
        )
    )
    if bank is None:
        raise GeoError("not_found", "Question bank not found", 404)
    return bank


def get_version(
    db: Session, *, site_id: uuid.UUID, version_id: uuid.UUID
) -> GeoQuestionBankVersion:
    version = db.scalar(
        select(GeoQuestionBankVersion).where(
            GeoQuestionBankVersion.site_id == site_id,
            GeoQuestionBankVersion.id == version_id,
        )
    )
    if version is None:
        raise GeoError("not_found", "Bank version not found", 404)
    return version


__all__ = [
    "add_draft_version",
    "create_bank",
    "get_bank",
    "get_version",
    "publish_version",
]
