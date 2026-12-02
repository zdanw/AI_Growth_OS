"""Source date coverage pointers/history + rankable day helpers (Task 9)."""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Mapping, Sequence
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import (
    Ga4ConversionDaily,
    Ga4DefinitionDateStatus,
    SourceDateCoverage,
    SourceDateCoverageHistory,
)

DATASET_GSC_PAGE = "gsc_page"
DATASET_GSC_QUERY = "gsc_query"
DATASET_GSC_QUERY_PAGE = "gsc_query_page"
DATASET_GA4_LANDING_EVENT = "ga4_landing_event"

COVERAGE_STATUSES = frozenset({"complete", "partial", "delayed", "failed"})
# schema_restriction only disables event-level unique capability; aggregate
# event_count coverage may still be complete (see evaluate_quality_capabilities).
_QUALITY_FAILURE_KEYS = frozenset(
    {
        "shards_failed",
        "pages_failed",
        "truncated",
        "sampling",
        "delayed",
    }
)


class CoverageError(ValueError):
    """Invalid coverage write."""


def content_fingerprint(parts: Mapping[str, Any]) -> str:
    """Stable SHA-256 over a normalized JSON summary of the committed batch."""
    normalized = _normalize_for_fingerprint(parts)
    payload = json.dumps(
        normalized, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _normalize_for_fingerprint(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(k): _normalize_for_fingerprint(value[k]) for k in sorted(value, key=str)}
    if isinstance(value, (list, tuple)):
        items = [_normalize_for_fingerprint(v) for v in value]
        try:
            return sorted(items, key=lambda x: json.dumps(x, sort_keys=True))
        except TypeError:
            return items
    if isinstance(value, (uuid.UUID, date, datetime)):
        return str(value)
    return value


def _assert_complete_allowed(status: str, quality_flags: dict[str, Any] | None) -> None:
    if status != "complete":
        return
    flags = quality_flags or {}
    for key in _QUALITY_FAILURE_KEYS:
        failed = flags.get(key)
        if failed in (None, False, [], {}, ""):
            continue
        raise CoverageError(
            f"status=complete forbidden when quality_flags contain {key}={failed!r}"
        )


def record_coverage(
    db: Session,
    *,
    site_id: uuid.UUID,
    source: str,
    dataset: str,
    day: date,
    status: str,
    sync_batch_id: uuid.UUID,
    batch_fingerprint: str,
    quality_flags: dict[str, Any] | None = None,
    ga4_binding_id: uuid.UUID | None = None,
    ga4_binding_version: int | None = None,
    reason: str | None = None,
    evaluated_at: datetime | None = None,
) -> SourceDateCoverage:
    """Atomically append history and advance the current coverage pointer.

    Caller must invoke this in the same DB transaction as the source writes for
    ``sync_batch_id``. Locks the pointer row with FOR UPDATE before generation++.
    ``batch_fingerprint`` is the committed-batch content fingerprint (column name
    remains ``content_fingerprint``).
    """
    if status not in COVERAGE_STATUSES:
        raise CoverageError(f"Invalid coverage status: {status!r}")
    if source == "ga4" and (ga4_binding_id is None or ga4_binding_version is None):
        raise CoverageError("GA4 coverage requires ga4_binding_id and ga4_binding_version")
    _assert_complete_allowed(status, quality_flags)

    now = evaluated_at or datetime.now(timezone.utc)

    pointer = db.scalar(
        select(SourceDateCoverage)
        .where(
            SourceDateCoverage.site_id == site_id,
            SourceDateCoverage.source == source,
            SourceDateCoverage.dataset == dataset,
            SourceDateCoverage.date == day,
        )
        .with_for_update()
    )

    if pointer is None:
        generation = 1
        pointer = SourceDateCoverage(
            id=uuid.uuid4(),
            site_id=site_id,
            source=source,
            dataset=dataset,
            date=day,
            status=status,
            coverage_generation=generation,
            content_fingerprint=batch_fingerprint,
            quality_flags=quality_flags,
            ga4_binding_id=ga4_binding_id,
            ga4_binding_version=ga4_binding_version,
            sync_batch_id=sync_batch_id,
            current_history_id=None,
            reason=reason,
        )
        db.add(pointer)
        db.flush()
    else:
        generation = int(pointer.coverage_generation) + 1
        pointer.status = status
        pointer.coverage_generation = generation
        pointer.content_fingerprint = batch_fingerprint
        pointer.quality_flags = quality_flags
        pointer.ga4_binding_id = ga4_binding_id
        pointer.ga4_binding_version = ga4_binding_version
        pointer.sync_batch_id = sync_batch_id
        pointer.reason = reason

    history = SourceDateCoverageHistory(
        id=uuid.uuid4(),
        site_id=site_id,
        source=source,
        dataset=dataset,
        date=day,
        coverage_generation=generation,
        status=status,
        content_fingerprint=batch_fingerprint,
        quality_flags=quality_flags,
        ga4_binding_id=ga4_binding_id,
        ga4_binding_version=ga4_binding_version,
        sync_batch_id=sync_batch_id,
        evaluated_at=now,
    )
    db.add(history)
    db.flush()

    pointer.current_history_id = history.id
    db.flush()
    return pointer


def _coverage_status(
    db: Session, *, site_id: uuid.UUID, source: str, dataset: str, day: date
) -> str | None:
    return db.scalar(
        select(SourceDateCoverage.status).where(
            SourceDateCoverage.site_id == site_id,
            SourceDateCoverage.source == source,
            SourceDateCoverage.dataset == dataset,
            SourceDateCoverage.date == day,
        )
    )


def is_rankable_day(db: Session, *, site_id: uuid.UUID, day: date) -> bool:
    """``gsc_page complete ∧ ga4_landing_event complete`` (query partial does not veto)."""
    gsc = _coverage_status(
        db, site_id=site_id, source="gsc", dataset=DATASET_GSC_PAGE, day=day
    )
    ga4 = _coverage_status(
        db,
        site_id=site_id,
        source="ga4",
        dataset=DATASET_GA4_LANDING_EVENT,
        day=day,
    )
    return gsc == "complete" and ga4 == "complete"


def rankable_day_statuses(
    db: Session, *, site_id: uuid.UUID, days: Sequence[date]
) -> dict[date, bool]:
    if not days:
        return {}
    rows = db.execute(
        select(
            SourceDateCoverage.date,
            SourceDateCoverage.dataset,
            SourceDateCoverage.status,
        ).where(
            SourceDateCoverage.site_id == site_id,
            SourceDateCoverage.date.in_(list(days)),
            SourceDateCoverage.dataset.in_(
                [DATASET_GSC_PAGE, DATASET_GA4_LANDING_EVENT]
            ),
        )
    ).all()
    by_day: dict[date, dict[str, str]] = {d: {} for d in days}
    for d, dataset, status in rows:
        by_day.setdefault(d, {})[dataset] = status
    return {
        d: (
            by_day.get(d, {}).get(DATASET_GSC_PAGE) == "complete"
            and by_day.get(d, {}).get(DATASET_GA4_LANDING_EVENT) == "complete"
        )
        for d in days
    }


def known_zero_allowed(
    db: Session,
    *,
    site_id: uuid.UUID,
    day: date,
    conversion_definition_id: uuid.UUID,
    config_version: int,
) -> bool:
    """True only when a complete definition_date_status row exists.

    Missing status rows must never be inferred as known zero (T9 helper for T11).
    """
    row = db.scalar(
        select(Ga4DefinitionDateStatus).where(
            Ga4DefinitionDateStatus.site_id == site_id,
            Ga4DefinitionDateStatus.date == day,
            Ga4DefinitionDateStatus.conversion_definition_id
            == conversion_definition_id,
            Ga4DefinitionDateStatus.config_version == config_version,
        )
    )
    if row is None:
        return False
    return row.status == "complete"


def conversion_value_or_unknown(
    db: Session,
    *,
    site_id: uuid.UUID,
    day: date,
    conversion_definition_id: uuid.UUID,
    config_version: int,
) -> Decimal | None:
    """Sum conversion contributions, or ``None`` when absence ≠ known zero."""
    if not known_zero_allowed(
        db,
        site_id=site_id,
        day=day,
        conversion_definition_id=conversion_definition_id,
        config_version=config_version,
    ):
        return None

    total = db.scalar(
        select(func.coalesce(func.sum(Ga4ConversionDaily.realized_value_component), 0)).where(
            Ga4ConversionDaily.site_id == site_id,
            Ga4ConversionDaily.date == day,
            Ga4ConversionDaily.conversion_definition_id == conversion_definition_id,
            Ga4ConversionDaily.config_version == config_version,
        )
    )
    return Decimal(total) if total is not None else Decimal("0")
