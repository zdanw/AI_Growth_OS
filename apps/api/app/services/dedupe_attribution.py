"""GA4 definition evaluation, global dedupe attribution, scope proof, outbox (Task 11)."""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models import (
    Ga4AttributionRevision,
    Ga4ConversionDaily,
    Ga4DedupeAttribution,
    Ga4DedupeScopeCoverageHead,
    Ga4DedupeScopeProof,
    Ga4DefinitionDateStatus,
    Ga4LandingEventDaily,
    Ga4LandingEventRaw,
    Ga4RecomputeOutbox,
    SiteValueHead,
    SourceDateCoverage,
)
from app.services.coverage import DATASET_GA4_LANDING_EVENT, known_zero_allowed
from app.services.value_recompute import mark_stale_and_enqueue

CAP_READY = "ready"
CAP_DEGRADED = "degraded"
CAP_UNSUPPORTED = "unsupported"
CAP_UNKNOWN = "unknown"

MODE_EVENT_COUNT = "event_count"
MODE_UNIQUE = "unique_conversion_id"

OUTBOX_PENDING = "pending"
OUTBOX_LEASED = "leased"
OUTBOX_PROCESSING = "processing"
OUTBOX_DONE = "done"
OUTBOX_FAILED = "failed"
OUTBOX_SUPERSEDED = "superseded"

_ACTIVE_OUTBOX = frozenset({OUTBOX_LEASED, OUTBOX_PROCESSING})


class AttributionError(ValueError):
    """Invalid attribution / outbox / scope operation."""


def dates_hash(dates: list[date]) -> str:
    normalized = sorted({d.isoformat() for d in dates})
    payload = json.dumps(normalized, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def evaluate_quality_capabilities(
    quality_flags: dict[str, Any] | None,
    *,
    unique_five_ready: bool,
) -> tuple[str, str]:
    """Map GA4 quality metadata + unique five-check into dual capability dims."""
    flags = quality_flags or {}
    aggregate = CAP_READY
    unique = CAP_READY if unique_five_ready else CAP_UNSUPPORTED

    if flags.get("sampling") or flags.get("samplingMetadatas"):
        aggregate = CAP_DEGRADED
        unique = CAP_UNSUPPORTED
    if flags.get("data_loss_from_other") or flags.get("other_row") or flags.get("(other)"):
        aggregate = CAP_DEGRADED
        unique = CAP_UNSUPPORTED
    if flags.get("truncated") or flags.get("dataTruncationReasons"):
        aggregate = CAP_DEGRADED
        unique = CAP_UNSUPPORTED
    if flags.get("thresholding") or flags.get("subjectToThresholding"):
        aggregate = CAP_DEGRADED
        unique = CAP_UNSUPPORTED
    if flags.get("schema_restriction") or flags.get("schemaRestrictionResponse"):
        unique = CAP_UNSUPPORTED
    if flags.get("failed") or flags.get("shards_failed"):
        return CAP_UNKNOWN, CAP_UNKNOWN
    return aggregate, unique


def resolve_definition_day_status(
    *,
    counting_mode: str,
    aggregate_cap: str,
    unique_cap: str,
    source_status: str,
    scope_complete: bool | None,
) -> str:
    """Compatibility matrix → definition_date_status.status."""
    if source_status == "failed":
        return "failed"
    source_complete = source_status == "complete"
    if aggregate_cap == CAP_UNKNOWN or unique_cap == CAP_UNKNOWN:
        return "partial" if source_complete else "failed"
    if not source_complete:
        return "partial"

    if counting_mode == MODE_EVENT_COUNT:
        if aggregate_cap == CAP_READY:
            return "complete"
        return "partial"

    # unique_conversion_id
    if aggregate_cap != CAP_READY:
        return "partial"
    if unique_cap != CAP_READY:
        return "partial"
    if scope_complete is not True:
        return "partial"
    return "complete"


def upsert_definition_date_status(
    db: Session,
    *,
    site_id: uuid.UUID,
    day: date,
    conversion_definition_id: uuid.UUID,
    config_version: int,
    counting_mode: str,
    aggregate_cap: str,
    unique_cap: str,
    status: str,
    reason: str | None = None,
    evaluated_at: datetime | None = None,
) -> Ga4DefinitionDateStatus:
    now = evaluated_at or datetime.now(timezone.utc)
    row = db.scalar(
        select(Ga4DefinitionDateStatus)
        .where(
            Ga4DefinitionDateStatus.site_id == site_id,
            Ga4DefinitionDateStatus.date == day,
            Ga4DefinitionDateStatus.conversion_definition_id
            == conversion_definition_id,
            Ga4DefinitionDateStatus.config_version == config_version,
        )
        .with_for_update()
    )
    if row is None:
        row = Ga4DefinitionDateStatus(
            id=uuid.uuid4(),
            site_id=site_id,
            date=day,
            conversion_definition_id=conversion_definition_id,
            config_version=config_version,
            requested_counting_mode=counting_mode,
            status=status,
            aggregate_count_capability=aggregate_cap,
            event_level_unique_capability=unique_cap,
            evaluated_at=now,
            reason=reason,
        )
        db.add(row)
    else:
        row.requested_counting_mode = counting_mode
        row.status = status
        row.aggregate_count_capability = aggregate_cap
        row.event_level_unique_capability = unique_cap
        row.evaluated_at = now
        row.reason = reason
    db.flush()
    return row


def lock_attribution_revision(
    db: Session,
    *,
    site_id: uuid.UUID,
    conversion_definition_id: uuid.UUID,
    config_version: int,
) -> Ga4AttributionRevision:
    row = db.scalar(
        select(Ga4AttributionRevision)
        .where(
            Ga4AttributionRevision.site_id == site_id,
            Ga4AttributionRevision.conversion_definition_id
            == conversion_definition_id,
            Ga4AttributionRevision.config_version == config_version,
        )
        .with_for_update()
    )
    if row is None:
        row = Ga4AttributionRevision(
            site_id=site_id,
            conversion_definition_id=conversion_definition_id,
            config_version=config_version,
            revision=0,
            updated_at=datetime.now(timezone.utc),
        )
        db.add(row)
        db.flush()
        row = db.scalar(
            select(Ga4AttributionRevision)
            .where(
                Ga4AttributionRevision.site_id == site_id,
                Ga4AttributionRevision.conversion_definition_id
                == conversion_definition_id,
                Ga4AttributionRevision.config_version == config_version,
            )
            .with_for_update()
        )
        assert row is not None
    return row


def bump_attribution_revision(
    db: Session,
    *,
    site_id: uuid.UUID,
    conversion_definition_id: uuid.UUID,
    config_version: int,
) -> int:
    row = lock_attribution_revision(
        db,
        site_id=site_id,
        conversion_definition_id=conversion_definition_id,
        config_version=config_version,
    )
    row.revision = int(row.revision) + 1
    row.updated_at = datetime.now(timezone.utc)
    db.flush()
    return int(row.revision)


def enqueue_ga4_outbox(
    db: Session,
    *,
    site_id: uuid.UUID,
    conversion_definition_id: uuid.UUID,
    config_version: int,
    affected_dates: list[date],
    attribution_revision: int,
    channel: str = "organic",
    window_days: int = 28,
    reason_codes: list[str] | None = None,
    enqueue_value: bool = True,
) -> Ga4RecomputeOutbox:
    """Merge/create GA4 outbox under revision row lock; optionally enqueue Value."""
    lock_attribution_revision(
        db,
        site_id=site_id,
        conversion_definition_id=conversion_definition_id,
        config_version=config_version,
    )
    now = datetime.now(timezone.utc)
    dates = sorted(set(affected_dates))
    if not dates:
        raise AttributionError("affected_dates must be non-empty")

    pending = db.scalar(
        select(Ga4RecomputeOutbox)
        .where(
            Ga4RecomputeOutbox.site_id == site_id,
            Ga4RecomputeOutbox.conversion_definition_id == conversion_definition_id,
            Ga4RecomputeOutbox.config_version == config_version,
            Ga4RecomputeOutbox.status == OUTBOX_PENDING,
        )
        .with_for_update()
        .order_by(Ga4RecomputeOutbox.created_at.asc())
    )
    if pending is not None:
        merged = sorted(set(pending.affected_dates) | set(dates))
        pending.affected_dates = merged
        pending.affected_dates_hash = dates_hash(merged)
        pending.payload_version = int(pending.payload_version) + 1
        pending.attribution_revision = attribution_revision
        pending.updated_at = now
        db.flush()
        outbox = pending
    else:
        active = db.scalar(
            select(Ga4RecomputeOutbox)
            .where(
                Ga4RecomputeOutbox.site_id == site_id,
                Ga4RecomputeOutbox.conversion_definition_id
                == conversion_definition_id,
                Ga4RecomputeOutbox.config_version == config_version,
                Ga4RecomputeOutbox.status.in_(list(_ACTIVE_OUTBOX)),
            )
            .with_for_update()
            .order_by(Ga4RecomputeOutbox.created_at.desc())
        )
        outbox = Ga4RecomputeOutbox(
            id=uuid.uuid4(),
            site_id=site_id,
            conversion_definition_id=conversion_definition_id,
            config_version=config_version,
            affected_dates=dates,
            affected_dates_hash=dates_hash(dates),
            payload_version=1,
            attribution_revision=attribution_revision,
            status=OUTBOX_PENDING,
            attempt_count=0,
            updated_at=now,
        )
        db.add(outbox)
        db.flush()
        if active is not None:
            active.status = OUTBOX_SUPERSEDED
            active.successor_outbox_id = outbox.id
            active.updated_at = now
            db.flush()

    # Explicitly store value-channel targeting on the instance for mark_done.
    # (Not a DB column in the frozen dictionary; same-session + getattr path.)
    outbox.channel = channel  # type: ignore[attr-defined]
    outbox.window_days = window_days  # type: ignore[attr-defined]

    if enqueue_value:
        mark_stale_and_enqueue(
            db,
            site_id=site_id,
            channel=channel,
            window_days=window_days,
            reason_codes=reason_codes or ["ga4_attribution_changed"],
            trigger_refs=[{"ga4_outbox_id": str(outbox.id)}],
            blocking_ga4_outbox_ids=[outbox.id],
            stale_reason="ga4_attribution_revision",
        )
    return outbox


def _resolve_outbox_channel_window(
    db: Session,
    outbox: Ga4RecomputeOutbox,
    *,
    channel: str | None,
    window_days: int | None,
) -> tuple[str, int]:
    """Resolve value channel/window from args, outbox-stored attrs, or related queue.

    No silent ``organic``/``28`` defaults — those must be explicitly stored on the
    outbox (instance attrs set at enqueue) or passed by the caller.
    """
    resolved_channel = channel
    resolved_window = window_days
    if resolved_channel is None:
        resolved_channel = getattr(outbox, "channel", None)
    if resolved_window is None:
        resolved_window = getattr(outbox, "window_days", None)
    if resolved_channel is not None and resolved_window is not None:
        return str(resolved_channel), int(resolved_window)

    # Fall back to a value queue row that lists this outbox as a blocker
    # (enqueue_ga4_outbox wrote channel/window there).
    from app.models import ValueRecomputeQueue

    rows = db.scalars(
        select(ValueRecomputeQueue)
        .where(ValueRecomputeQueue.site_id == outbox.site_id)
        .order_by(ValueRecomputeQueue.created_at.desc())
    ).all()
    for row in rows:
        blockers = list(row.blocking_ga4_outbox_ids or [])
        if outbox.id in blockers:
            return str(row.channel), int(row.window_days)
        for ref in _as_trigger_list_safe(row.trigger_refs):
            if (
                isinstance(ref, dict)
                and str(ref.get("ga4_outbox_id") or "") == str(outbox.id)
            ):
                return str(row.channel), int(row.window_days)

    raise AttributionError(
        "channel/window_days must be passed or stored on outbox "
        "(no silent organic/28 default)"
    )


def _as_trigger_list_safe(trigger_refs: Any) -> list[Any]:
    if isinstance(trigger_refs, dict):
        return [trigger_refs]
    if isinstance(trigger_refs, list):
        return list(trigger_refs)
    return []


def mark_ga4_outbox_done(
    db: Session,
    *,
    outbox_id: uuid.UUID,
    expected_payload_version: int | None = None,
    expected_attribution_revision: int | None = None,
    channel: str | None = None,
    window_days: int | None = None,
) -> Ga4RecomputeOutbox:
    """Mark outbox done. Must NOT clear site_value_head.

    Value recompute channel/window come from ``channel``/``window_days`` args,
    attributes stored on the outbox at enqueue time, or the related value queue
    row — never a hardcoded organic/28 fallback.
    """
    outbox = db.scalar(
        select(Ga4RecomputeOutbox)
        .where(Ga4RecomputeOutbox.id == outbox_id)
        .with_for_update()
    )
    if outbox is None:
        raise AttributionError(f"Unknown outbox {outbox_id}")
    if outbox.status == OUTBOX_DONE:
        return outbox
    if outbox.status == OUTBOX_SUPERSEDED:
        raise AttributionError("cannot mark superseded outbox done")
    if expected_payload_version is not None and int(outbox.payload_version) != int(
        expected_payload_version
    ):
        raise AttributionError("outbox payload_version mismatch; cannot mark done")
    if expected_attribution_revision is not None and int(
        outbox.attribution_revision
    ) != int(expected_attribution_revision):
        raise AttributionError("outbox attribution_revision mismatch; cannot mark done")

    resolved_channel, resolved_window = _resolve_outbox_channel_window(
        db, outbox, channel=channel, window_days=window_days
    )

    outbox.status = OUTBOX_DONE
    outbox.completed_at = datetime.now(timezone.utc)
    outbox.updated_at = outbox.completed_at
    outbox.lease_owner = None
    outbox.lease_until = None
    db.flush()
    # Wake value queue by ensuring a pending enqueue exists; still leave head stale.
    mark_stale_and_enqueue(
        db,
        site_id=outbox.site_id,
        channel=resolved_channel,
        window_days=resolved_window,
        reason_codes=["ga4_outbox_done"],
        trigger_refs=[{"ga4_outbox_id": str(outbox.id), "event": "done"}],
        blocking_ga4_outbox_ids=[],
        stale_reason="ga4_outbox_done_awaiting_value",
    )
    return outbox


def try_clear_lpv_head(
    db: Session,
    *,
    site_id: uuid.UUID,
    channel: str,
    window_days: int,
    expected_input_fingerprint: str,
    expected_stale: bool = True,
) -> bool:
    """Minimal head CAS stub: clear stale only when fingerprint still matches.

    Old workers holding a stale fingerprint must fail when head was re-staled
    with a newer expected_input_fingerprint.
    """
    head = db.scalar(
        select(SiteValueHead)
        .where(
            SiteValueHead.site_id == site_id,
            SiteValueHead.channel == channel,
            SiteValueHead.window_days == window_days,
        )
        .with_for_update()
    )
    if head is None:
        return False
    if expected_stale and not head.is_stale:
        return False
    if head.expected_input_fingerprint != expected_input_fingerprint:
        return False
    head.is_stale = False
    head.stale_reason = None
    head.updated_at = datetime.now(timezone.utc)
    db.flush()
    return True


def attribute_raw_events(
    db: Session,
    *,
    site_id: uuid.UUID,
    conversion_definition_id: uuid.UUID,
    config_version: int,
    event_name: str,
    raw_events: list[Ga4LandingEventRaw],
    attribution_method: str = "first_observed",
    channel: str = "organic",
    window_days: int = 28,
) -> dict[str, Any]:
    """Atomically attribute keyed raw events; bump revision+outbox on change/conflict.

    Only rows with has_dedupe_key enter attribution. Same unique across LPs claims
    a single winner (no double count).
    """
    keyed = [
        r
        for r in raw_events
        if r.has_dedupe_key and r.dedupe_key_name and r.dedupe_key_value
    ]
    if not keyed:
        return {"winners": 0, "conflicts": 0, "revision": None, "outbox_id": None}

    rev_row = lock_attribution_revision(
        db,
        site_id=site_id,
        conversion_definition_id=conversion_definition_id,
        config_version=config_version,
    )
    changed_dates: set[date] = set()
    winners = 0
    conflicts = 0
    revision_bumped = False

    # Group by dedupe key
    by_key: dict[tuple[str, str], list[Ga4LandingEventRaw]] = {}
    for raw in keyed:
        by_key.setdefault((raw.dedupe_key_name or "", raw.dedupe_key_value or ""), []).append(
            raw
        )

    for (key_name, key_value), group in by_key.items():
        group_sorted = sorted(group, key=lambda r: (r.observed_at, str(r.id)))
        preferred = group_sorted[0]
        existing = db.scalar(
            select(Ga4DedupeAttribution)
            .where(
                Ga4DedupeAttribution.site_id == site_id,
                Ga4DedupeAttribution.conversion_definition_id
                == conversion_definition_id,
                Ga4DedupeAttribution.config_version == config_version,
                Ga4DedupeAttribution.event_name == event_name,
                Ga4DedupeAttribution.dedupe_key_name == key_name,
                Ga4DedupeAttribution.dedupe_key_value == key_value,
            )
            .with_for_update()
        )
        # Ambiguous same-instant distinct landings → conflict
        ambiguous = (
            len(group_sorted) > 1
            and group_sorted[0].observed_at == group_sorted[1].observed_at
            and (
                group_sorted[0].raw_path != group_sorted[1].raw_path
                or group_sorted[0].channel_group != group_sorted[1].channel_group
            )
        )
        if ambiguous:
            conflicts += 1
            if existing is None:
                existing = Ga4DedupeAttribution(
                    id=uuid.uuid4(),
                    site_id=site_id,
                    conversion_definition_id=conversion_definition_id,
                    config_version=config_version,
                    event_name=event_name,
                    dedupe_key_name=key_name,
                    dedupe_key_value=key_value,
                    winner_raw_event_id=None,
                    winner_date=None,
                    winner_raw_path=None,
                    winner_channel_group=None,
                    attribution_method=attribution_method,
                    status="conflict",
                    conflict_reason="ambiguous_landing",
                    attribution_epoch=1,
                )
                db.add(existing)
            else:
                existing.status = "conflict"
                existing.conflict_reason = "ambiguous_landing"
                existing.winner_raw_event_id = None
                existing.winner_date = None
                existing.winner_raw_path = None
                existing.winner_channel_group = None
                existing.attribution_epoch = int(existing.attribution_epoch) + 1
            for r in group_sorted:
                changed_dates.add(r.date)
            revision_bumped = True
            continue

        if existing is None:
            existing = Ga4DedupeAttribution(
                id=uuid.uuid4(),
                site_id=site_id,
                conversion_definition_id=conversion_definition_id,
                config_version=config_version,
                event_name=event_name,
                dedupe_key_name=key_name,
                dedupe_key_value=key_value,
                winner_raw_event_id=preferred.id,
                winner_date=preferred.date,
                winner_raw_path=preferred.raw_path,
                winner_channel_group=preferred.channel_group,
                attribution_method=attribution_method,
                status="attributed",
                conflict_reason=None,
                attribution_epoch=1,
            )
            db.add(existing)
            winners += 1
            changed_dates.add(preferred.date)
            revision_bumped = True
        elif existing.winner_raw_event_id != preferred.id or existing.status != "attributed":
            old_date = existing.winner_date
            existing.winner_raw_event_id = preferred.id
            existing.winner_date = preferred.date
            existing.winner_raw_path = preferred.raw_path
            existing.winner_channel_group = preferred.channel_group
            existing.status = "attributed"
            existing.conflict_reason = None
            existing.attribution_epoch = int(existing.attribution_epoch) + 1
            existing.updated_at = datetime.now(timezone.utc)
            winners += 1
            changed_dates.add(preferred.date)
            if old_date is not None:
                changed_dates.add(old_date)
            revision_bumped = True
        else:
            winners += 1

    db.flush()
    outbox_id = None
    revision = int(rev_row.revision)
    if revision_bumped:
        revision = bump_attribution_revision(
            db,
            site_id=site_id,
            conversion_definition_id=conversion_definition_id,
            config_version=config_version,
        )
        outbox = enqueue_ga4_outbox(
            db,
            site_id=site_id,
            conversion_definition_id=conversion_definition_id,
            config_version=config_version,
            affected_dates=sorted(changed_dates) or [keyed[0].date],
            attribution_revision=revision,
            channel=channel,
            window_days=window_days,
            reason_codes=["ga4_attribution_changed"],
        )
        outbox_id = outbox.id

    return {
        "winners": winners,
        "conflicts": conflicts,
        "unresolved": 0,
        "revision": revision if revision_bumped else int(rev_row.revision),
        "outbox_id": outbox_id,
        "changed_dates": sorted(changed_dates),
    }


def revoke_attribution(
    db: Session,
    *,
    site_id: uuid.UUID,
    conversion_definition_id: uuid.UUID,
    config_version: int,
    event_name: str,
    dedupe_key_name: str,
    dedupe_key_value: str,
    reason: str = "revoked",
    channel: str = "organic",
    window_days: int = 28,
) -> dict[str, Any]:
    """Revoke a winner → ``unresolved``; bump revision + GA4 outbox.

    Unique contributions must not be treated as known while unresolved.
    """
    lock_attribution_revision(
        db,
        site_id=site_id,
        conversion_definition_id=conversion_definition_id,
        config_version=config_version,
    )
    existing = db.scalar(
        select(Ga4DedupeAttribution)
        .where(
            Ga4DedupeAttribution.site_id == site_id,
            Ga4DedupeAttribution.conversion_definition_id == conversion_definition_id,
            Ga4DedupeAttribution.config_version == config_version,
            Ga4DedupeAttribution.event_name == event_name,
            Ga4DedupeAttribution.dedupe_key_name == dedupe_key_name,
            Ga4DedupeAttribution.dedupe_key_value == dedupe_key_value,
        )
        .with_for_update()
    )
    if existing is None:
        raise AttributionError(
            f"No attribution row for key {dedupe_key_name}={dedupe_key_value!r}"
        )
    if existing.status == "unresolved" and existing.winner_raw_event_id is None:
        return {
            "status": "unresolved",
            "revision": None,
            "outbox_id": None,
            "changed_dates": [],
        }

    old_date = existing.winner_date
    existing.status = "unresolved"
    existing.conflict_reason = reason
    existing.winner_raw_event_id = None
    existing.winner_date = None
    existing.winner_raw_path = None
    existing.winner_channel_group = None
    existing.attribution_epoch = int(existing.attribution_epoch) + 1
    existing.updated_at = datetime.now(timezone.utc)
    db.flush()

    if old_date is None:
        raise AttributionError("cannot revoke attribution without a prior winner_date")
    changed_dates = [old_date]

    revision = bump_attribution_revision(
        db,
        site_id=site_id,
        conversion_definition_id=conversion_definition_id,
        config_version=config_version,
    )
    # Callers rewriting conversion_daily for affected days must clear known uniques.
    outbox = enqueue_ga4_outbox(
        db,
        site_id=site_id,
        conversion_definition_id=conversion_definition_id,
        config_version=config_version,
        affected_dates=changed_dates,
        attribution_revision=revision,
        channel=channel,
        window_days=window_days,
        reason_codes=["ga4_attribution_revoked"],
    )
    return {
        "status": "unresolved",
        "revision": revision,
        "outbox_id": outbox.id,
        "changed_dates": changed_dates,
    }


def claimed_unique_paths(
    db: Session,
    *,
    site_id: uuid.UUID,
    conversion_definition_id: uuid.UUID,
    config_version: int,
    day: date,
) -> list[str]:
    """Landing paths that won attribution for ``day`` (cross-LP dedupe proof helper)."""
    rows = db.execute(
        select(Ga4DedupeAttribution.winner_raw_path).where(
            Ga4DedupeAttribution.site_id == site_id,
            Ga4DedupeAttribution.conversion_definition_id == conversion_definition_id,
            Ga4DedupeAttribution.config_version == config_version,
            Ga4DedupeAttribution.winner_date == day,
            Ga4DedupeAttribution.status == "attributed",
        )
    ).all()
    return sorted({r[0] for r in rows if r[0]})


def build_scope_fingerprint(
    db: Session,
    *,
    site_id: uuid.UUID,
    ga4_binding_id: uuid.UUID,
    ga4_binding_version: int,
    property_id: str | None,
    property_timezone: str | None,
    start: date,
    end: date,
) -> dict[str, Any]:
    coverages = db.execute(
        select(SourceDateCoverage).where(
            SourceDateCoverage.site_id == site_id,
            SourceDateCoverage.source == "ga4",
            SourceDateCoverage.dataset == DATASET_GA4_LANDING_EVENT,
            SourceDateCoverage.date >= start,
            SourceDateCoverage.date <= end,
        )
    ).scalars().all()
    days = {
        c.date.isoformat(): {
            "coverage_generation": int(c.coverage_generation),
            "status": c.status,
            "content_fingerprint": c.content_fingerprint,
            "quality_flags": c.quality_flags or {},
            "ga4_binding_id": str(c.ga4_binding_id) if c.ga4_binding_id else None,
            "ga4_binding_version": c.ga4_binding_version,
        }
        for c in coverages
    }
    return {
        "ga4_property_id": property_id,
        "ga4_binding_id": str(ga4_binding_id),
        "ga4_binding_version": ga4_binding_version,
        "ga4_property_timezone": property_timezone,
        "source_dataset": DATASET_GA4_LANDING_EVENT,
        "days": days,
    }


def issue_scope_proof(
    db: Session,
    *,
    site_id: uuid.UUID,
    conversion_definition_id: uuid.UUID,
    config_version: int,
    ga4_binding_id: uuid.UUID,
    ga4_binding_version: int,
    scope_start_date: date,
    scope_end_date: date,
    property_id: str | None,
    property_timezone: str | None,
    status: str = "complete",
    reason: str | None = None,
) -> Ga4DedupeScopeProof:
    fp = build_scope_fingerprint(
        db,
        site_id=site_id,
        ga4_binding_id=ga4_binding_id,
        ga4_binding_version=ga4_binding_version,
        property_id=property_id,
        property_timezone=property_timezone,
        start=scope_start_date,
        end=scope_end_date,
    )
    head = db.scalar(
        select(Ga4DedupeScopeCoverageHead)
        .where(
            Ga4DedupeScopeCoverageHead.site_id == site_id,
            Ga4DedupeScopeCoverageHead.conversion_definition_id
            == conversion_definition_id,
            Ga4DedupeScopeCoverageHead.config_version == config_version,
        )
        .with_for_update()
    )
    generation = 1
    if head is not None and head.current_proof_id is not None:
        prev = db.get(Ga4DedupeScopeProof, head.current_proof_id)
        if prev is not None:
            generation = int(prev.reconciliation_generation) + 1

    proof = Ga4DedupeScopeProof(
        id=uuid.uuid4(),
        site_id=site_id,
        conversion_definition_id=conversion_definition_id,
        config_version=config_version,
        ga4_binding_id=ga4_binding_id,
        ga4_binding_version=ga4_binding_version,
        scope_start_date=scope_start_date,
        scope_end_date=scope_end_date,
        reconciliation_generation=generation,
        source_dataset=DATASET_GA4_LANDING_EVENT,
        source_coverage_fingerprint=fp,
        status=status,
        reason=reason,
        reconciled_at=datetime.now(timezone.utc),
    )
    db.add(proof)
    db.flush()

    if head is None:
        head = Ga4DedupeScopeCoverageHead(
            site_id=site_id,
            conversion_definition_id=conversion_definition_id,
            config_version=config_version,
            current_proof_id=proof.id,
            is_stale=False,
            updated_at=datetime.now(timezone.utc),
        )
        db.add(head)
    else:
        head.current_proof_id = proof.id
        head.is_stale = status != "complete"
        head.updated_at = datetime.now(timezone.utc)
    db.flush()
    return proof


def invalidate_scope_head(
    db: Session,
    *,
    site_id: uuid.UUID,
    conversion_definition_id: uuid.UUID,
    config_version: int,
    reason: str,
    affected_dates: list[date] | None = None,
    channel: str = "organic",
    window_days: int = 28,
) -> tuple[Ga4DedupeScopeCoverageHead | None, Ga4RecomputeOutbox | None]:
    """Mark scope head stale and enqueue outbox. Returns ``(head, outbox_or_none)``."""
    head = db.scalar(
        select(Ga4DedupeScopeCoverageHead)
        .where(
            Ga4DedupeScopeCoverageHead.site_id == site_id,
            Ga4DedupeScopeCoverageHead.conversion_definition_id
            == conversion_definition_id,
            Ga4DedupeScopeCoverageHead.config_version == config_version,
        )
        .with_for_update()
    )
    if head is None:
        return None, None
    head.is_stale = True
    head.updated_at = datetime.now(timezone.utc)
    db.flush()
    revision = bump_attribution_revision(
        db,
        site_id=site_id,
        conversion_definition_id=conversion_definition_id,
        config_version=config_version,
    )
    dates = affected_dates or []
    if not dates and head.current_proof_id:
        proof = db.get(Ga4DedupeScopeProof, head.current_proof_id)
        if proof is not None:
            cur = proof.scope_start_date
            while cur <= proof.scope_end_date:
                dates.append(cur)
                cur = date.fromordinal(cur.toordinal() + 1)
    outbox: Ga4RecomputeOutbox | None = None
    if dates:
        outbox = enqueue_ga4_outbox(
            db,
            site_id=site_id,
            conversion_definition_id=conversion_definition_id,
            config_version=config_version,
            affected_dates=dates,
            attribution_revision=revision,
            channel=channel,
            window_days=window_days,
            reason_codes=[reason],
        )
    return head, outbox


def reconcile_unique_scope_proofs(
    db: Session,
    *,
    site_id: uuid.UUID,
    config_version: int,
    definitions: list[dict[str, Any]],
    ga4_binding_id: uuid.UUID,
    ga4_binding_version: int,
    property_id: str | None,
    property_timezone: str | None,
) -> list[Ga4DedupeScopeProof]:
    """Issue/advance scope proofs when landing coverage is complete for unique defs.

    ``scope_start`` = max(definition effective_from, earliest complete coverage day).
    ``scope_end`` = contiguous complete watermark from that start under the current
    binding. Fingerprint is built from coverage rows; identical live proof is skipped.
    """
    issued: list[Ga4DedupeScopeProof] = []
    coverages = list(
        db.scalars(
            select(SourceDateCoverage)
            .where(
                SourceDateCoverage.site_id == site_id,
                SourceDateCoverage.source == "ga4",
                SourceDateCoverage.dataset == DATASET_GA4_LANDING_EVENT,
                SourceDateCoverage.status == "complete",
                SourceDateCoverage.ga4_binding_id == ga4_binding_id,
                SourceDateCoverage.ga4_binding_version == ga4_binding_version,
            )
            .order_by(SourceDateCoverage.date.asc())
        ).all()
    )
    if not coverages:
        return issued

    complete_dates = {c.date for c in coverages}
    earliest_complete = min(complete_dates)

    for d in definitions:
        if str(d.get("counting_mode") or MODE_EVENT_COUNT) != MODE_UNIQUE:
            continue
        def_id = uuid.UUID(str(d["id"]))
        effective_from: date | None = None
        raw_ef = d.get("effective_from")
        if raw_ef:
            effective_from = (
                date.fromisoformat(str(raw_ef)[:10])
                if not isinstance(raw_ef, date)
                else raw_ef
            )
        scope_start = (
            max(earliest_complete, effective_from)
            if effective_from is not None
            else earliest_complete
        )
        if scope_start not in complete_dates:
            # No contiguous complete day at/after the computed start.
            continue
        scope_end = scope_start
        cur = scope_start
        while cur in complete_dates:
            scope_end = cur
            cur = date.fromordinal(cur.toordinal() + 1)

        fp = build_scope_fingerprint(
            db,
            site_id=site_id,
            ga4_binding_id=ga4_binding_id,
            ga4_binding_version=ga4_binding_version,
            property_id=property_id,
            property_timezone=property_timezone,
            start=scope_start,
            end=scope_end,
        )
        # Fingerprint must include every day as complete under this binding.
        days_fp = fp.get("days") or {}
        ok = True
        check = scope_start
        while check <= scope_end:
            day_info = days_fp.get(check.isoformat())
            if (
                not isinstance(day_info, dict)
                or day_info.get("status") != "complete"
                or day_info.get("ga4_binding_id") != str(ga4_binding_id)
                or day_info.get("ga4_binding_version") != ga4_binding_version
            ):
                ok = False
                break
            check = date.fromordinal(check.toordinal() + 1)
        if not ok:
            continue

        head = db.scalar(
            select(Ga4DedupeScopeCoverageHead).where(
                Ga4DedupeScopeCoverageHead.site_id == site_id,
                Ga4DedupeScopeCoverageHead.conversion_definition_id == def_id,
                Ga4DedupeScopeCoverageHead.config_version == config_version,
            )
        )
        if (
            head is not None
            and not head.is_stale
            and head.current_proof_id is not None
        ):
            prev = db.get(Ga4DedupeScopeProof, head.current_proof_id)
            if (
                prev is not None
                and prev.status == "complete"
                and prev.scope_start_date == scope_start
                and prev.scope_end_date == scope_end
                and prev.ga4_binding_id == ga4_binding_id
                and int(prev.ga4_binding_version) == int(ga4_binding_version)
                and prev.source_coverage_fingerprint == fp
            ):
                continue

        proof = issue_scope_proof(
            db,
            site_id=site_id,
            conversion_definition_id=def_id,
            config_version=config_version,
            ga4_binding_id=ga4_binding_id,
            ga4_binding_version=ga4_binding_version,
            scope_start_date=scope_start,
            scope_end_date=scope_end,
            property_id=property_id,
            property_timezone=property_timezone,
            status="complete",
        )
        issued.append(proof)
    return issued


def scope_complete_for_day(
    db: Session,
    *,
    site_id: uuid.UUID,
    conversion_definition_id: uuid.UUID,
    config_version: int,
    day: date,
) -> bool:
    head = db.scalar(
        select(Ga4DedupeScopeCoverageHead).where(
            Ga4DedupeScopeCoverageHead.site_id == site_id,
            Ga4DedupeScopeCoverageHead.conversion_definition_id
            == conversion_definition_id,
            Ga4DedupeScopeCoverageHead.config_version == config_version,
        )
    )
    if head is None or head.is_stale or head.current_proof_id is None:
        return False
    proof = db.get(Ga4DedupeScopeProof, head.current_proof_id)
    if proof is None or proof.status != "complete":
        return False
    return proof.scope_start_date <= day <= proof.scope_end_date


def evaluate_definitions_for_day(
    db: Session,
    *,
    site_id: uuid.UUID,
    day: date,
    config_version: int,
    definitions: list[dict[str, Any]],
    quality_flags: dict[str, Any] | None,
    source_status: str,
    unique_five_ready: bool,
    timezone_mismatch: bool = False,
) -> list[Ga4DefinitionDateStatus]:
    """Write ga4_definition_date_status for each snapshot definition on ``day``."""
    aggregate_cap, unique_cap = evaluate_quality_capabilities(
        quality_flags, unique_five_ready=unique_five_ready
    )
    effective_source = source_status
    reason_tz: str | None = None
    if source_status == "failed":
        effective_source = "failed"
    elif timezone_mismatch:
        # Timezone mismatch blocks complete but is not a hard source failure.
        effective_source = "partial" if source_status == "complete" else source_status
        reason_tz = "timezone_mismatch"

    out: list[Ga4DefinitionDateStatus] = []
    for d in definitions:
        def_id = uuid.UUID(str(d["id"]))
        mode = str(d.get("counting_mode") or MODE_EVENT_COUNT)
        effective_from = d.get("effective_from")
        if effective_from:
            ef = (
                date.fromisoformat(str(effective_from)[:10])
                if not isinstance(effective_from, date)
                else effective_from
            )
            if day < ef:
                continue
        scope_ok: bool | None = None
        if mode == MODE_UNIQUE:
            scope_ok = scope_complete_for_day(
                db,
                site_id=site_id,
                conversion_definition_id=def_id,
                config_version=config_version,
                day=day,
            )
        status = resolve_definition_day_status(
            counting_mode=mode,
            aggregate_cap=aggregate_cap,
            unique_cap=unique_cap,
            source_status=effective_source,
            scope_complete=scope_ok,
        )
        reason = reason_tz
        if status == "failed":
            reason = reason or "source_failed"
        if status == "partial" and mode == MODE_UNIQUE and unique_cap != CAP_READY:
            reason = reason or "unique_unsupported"
        if status == "partial" and mode == MODE_UNIQUE and scope_ok is False:
            reason = reason or "scope_incomplete_or_before_start"
        row = upsert_definition_date_status(
            db,
            site_id=site_id,
            day=day,
            conversion_definition_id=def_id,
            config_version=config_version,
            counting_mode=mode,
            aggregate_cap=aggregate_cap,
            unique_cap=unique_cap,
            status=status,
            reason=reason,
        )
        out.append(row)
    return out


def _event_count_realized(
    definition: dict[str, Any], *, event_count: int, actual_value: Decimal | None
) -> tuple[Decimal | None, str]:
    """Return (realized_value_component, row_result_status) for event_count mode."""
    value_source = str(definition.get("value_source") or "fixed")
    if value_source == "fixed":
        fixed = definition.get("fixed_value")
        if fixed is None:
            return None, "partial"
        return Decimal(str(fixed)) * Decimal(event_count), "known"
    if value_source == "event_value":
        if actual_value is None:
            return None, "partial"
        return Decimal(str(actual_value)), "known"
    return None, "partial"


def write_conversion_daily_from_event_count(
    db: Session,
    *,
    site_id: uuid.UUID,
    day: date,
    definition: dict[str, Any],
    config_version: int,
    ga4_binding_id: uuid.UUID,
    aggregate_cap: str,
    unique_cap: str,
    source_currency: str | None = None,
) -> list[Ga4ConversionDaily]:
    """Materialize conversion_daily from ga4_landing_event_daily for event_count defs.

    Unique-mode definitions are skipped (they need attribution winners).
    """
    mode = str(definition.get("counting_mode") or MODE_EVENT_COUNT)
    if mode != MODE_EVENT_COUNT:
        return []

    event_name = str(definition.get("event_name") or "")
    if not event_name:
        return []
    def_id = uuid.UUID(str(definition["id"]))
    value_currency = str(definition.get("value_currency") or "").upper() or None

    landing_rows = db.scalars(
        select(Ga4LandingEventDaily).where(
            Ga4LandingEventDaily.site_id == site_id,
            Ga4LandingEventDaily.date == day,
            Ga4LandingEventDaily.ga4_binding_id == ga4_binding_id,
            Ga4LandingEventDaily.event_name == event_name,
        )
    ).all()
    by_lp: dict[tuple[str, str], Ga4LandingEventDaily] = {
        (r.raw_path, r.channel_group): r for r in landing_rows
    }

    existing_all = db.scalars(
        select(Ga4ConversionDaily).where(
            Ga4ConversionDaily.site_id == site_id,
            Ga4ConversionDaily.date == day,
            Ga4ConversionDaily.event_name == event_name,
            Ga4ConversionDaily.conversion_definition_id == def_id,
            Ga4ConversionDaily.config_version == config_version,
        )
    ).all()
    for row in existing_all:
        if (row.raw_path, row.channel_group) not in by_lp:
            db.execute(delete(Ga4ConversionDaily).where(Ga4ConversionDaily.id == row.id))
    db.flush()

    rows: list[Ga4ConversionDaily] = []
    for (path, channel_group), landing in by_lp.items():
        realized, row_status = _event_count_realized(
            definition,
            event_count=int(landing.event_count),
            actual_value=landing.actual_value,
        )
        currency = (
            landing.source_currency
            or source_currency
            or value_currency
        )
        if currency:
            currency = currency.upper()
        existing = db.scalar(
            select(Ga4ConversionDaily).where(
                Ga4ConversionDaily.site_id == site_id,
                Ga4ConversionDaily.date == day,
                Ga4ConversionDaily.raw_path == path,
                Ga4ConversionDaily.channel_group == channel_group,
                Ga4ConversionDaily.event_name == event_name,
                Ga4ConversionDaily.conversion_definition_id == def_id,
                Ga4ConversionDaily.config_version == config_version,
            )
        )
        if existing is None:
            existing = Ga4ConversionDaily(
                id=uuid.uuid4(),
                site_id=site_id,
                date=day,
                raw_path=path,
                channel_group=channel_group,
                event_name=event_name,
                conversion_definition_id=def_id,
                config_version=config_version,
                event_count=int(landing.event_count),
                realized_value_component=realized,
                source_currency=currency,
                unique_dedupe_claimed=False,
                aggregation_only=True,
                row_result_status=row_status,
                aggregate_count_capability=aggregate_cap,
                event_level_unique_capability=unique_cap,
                reasons=[],
                attribution_revision=0,
            )
            db.add(existing)
        else:
            existing.event_count = int(landing.event_count)
            existing.realized_value_component = realized
            existing.source_currency = currency
            existing.unique_dedupe_claimed = False
            existing.aggregation_only = True
            existing.row_result_status = row_status
            existing.aggregate_count_capability = aggregate_cap
            existing.event_level_unique_capability = unique_cap
            existing.attribution_revision = 0
        rows.append(existing)
    db.flush()
    return rows


def materialize_event_count_conversions_for_day(
    db: Session,
    *,
    site_id: uuid.UUID,
    day: date,
    config_version: int,
    definitions: list[dict[str, Any]],
    ga4_binding_id: uuid.UUID,
    quality_flags: dict[str, Any] | None,
    unique_five_ready: bool,
    source_currency: str | None = None,
) -> list[Ga4ConversionDaily]:
    """Write conversion_daily for all event_count definitions on one day."""
    aggregate_cap, unique_cap = evaluate_quality_capabilities(
        quality_flags, unique_five_ready=unique_five_ready
    )
    out: list[Ga4ConversionDaily] = []
    for definition in definitions:
        out.extend(
            write_conversion_daily_from_event_count(
                db,
                site_id=site_id,
                day=day,
                definition=definition,
                config_version=config_version,
                ga4_binding_id=ga4_binding_id,
                aggregate_cap=aggregate_cap,
                unique_cap=unique_cap,
                source_currency=source_currency,
            )
        )
    return out


def write_conversion_daily_from_attribution(
    db: Session,
    *,
    site_id: uuid.UUID,
    day: date,
    conversion_definition_id: uuid.UUID,
    config_version: int,
    event_name: str,
    attribution_revision: int,
    aggregate_cap: str,
    unique_cap: str,
) -> list[Ga4ConversionDaily]:
    """Materialize conversion_daily for current winners only; delete lost-LP ghosts."""
    winners = db.scalars(
        select(Ga4DedupeAttribution).where(
            Ga4DedupeAttribution.site_id == site_id,
            Ga4DedupeAttribution.conversion_definition_id == conversion_definition_id,
            Ga4DedupeAttribution.config_version == config_version,
            Ga4DedupeAttribution.event_name == event_name,
            Ga4DedupeAttribution.winner_date == day,
            Ga4DedupeAttribution.status == "attributed",
        )
    ).all()
    # Collapse by path+channel — one unique claim per winner key already enforced
    by_lp: dict[tuple[str, str], int] = {}
    for w in winners:
        key = (w.winner_raw_path or "", w.winner_channel_group or "")
        by_lp[key] = by_lp.get(key, 0) + 1

    # Drop former winner LPs so reattribution cannot double-count.
    existing_all = db.scalars(
        select(Ga4ConversionDaily).where(
            Ga4ConversionDaily.site_id == site_id,
            Ga4ConversionDaily.date == day,
            Ga4ConversionDaily.event_name == event_name,
            Ga4ConversionDaily.conversion_definition_id == conversion_definition_id,
            Ga4ConversionDaily.config_version == config_version,
        )
    ).all()
    for row in existing_all:
        if (row.raw_path, row.channel_group) not in by_lp:
            db.execute(
                delete(Ga4ConversionDaily).where(Ga4ConversionDaily.id == row.id)
            )
    db.flush()

    rows: list[Ga4ConversionDaily] = []
    for (path, channel_group), count in by_lp.items():
        existing = db.scalar(
            select(Ga4ConversionDaily).where(
                Ga4ConversionDaily.site_id == site_id,
                Ga4ConversionDaily.date == day,
                Ga4ConversionDaily.raw_path == path,
                Ga4ConversionDaily.channel_group == channel_group,
                Ga4ConversionDaily.event_name == event_name,
                Ga4ConversionDaily.conversion_definition_id == conversion_definition_id,
                Ga4ConversionDaily.config_version == config_version,
            )
        )
        if existing is None:
            existing = Ga4ConversionDaily(
                id=uuid.uuid4(),
                site_id=site_id,
                date=day,
                raw_path=path,
                channel_group=channel_group,
                event_name=event_name,
                conversion_definition_id=conversion_definition_id,
                config_version=config_version,
                event_count=count,
                realized_value_component=None,
                source_currency=None,
                unique_dedupe_claimed=True,
                aggregation_only=False,
                row_result_status="known",
                aggregate_count_capability=aggregate_cap,
                event_level_unique_capability=unique_cap,
                reasons=[],
                attribution_revision=attribution_revision,
            )
            db.add(existing)
        else:
            existing.event_count = count
            existing.unique_dedupe_claimed = True
            existing.aggregation_only = False
            existing.row_result_status = "known"
            existing.attribution_revision = attribution_revision
            existing.aggregate_count_capability = aggregate_cap
            existing.event_level_unique_capability = unique_cap
        rows.append(existing)
    db.flush()
    return rows


__all__ = [
    "AttributionError",
    "CAP_READY",
    "CAP_UNSUPPORTED",
    "CAP_UNKNOWN",
    "CAP_DEGRADED",
    "MODE_EVENT_COUNT",
    "MODE_UNIQUE",
    "attribute_raw_events",
    "bump_attribution_revision",
    "claimed_unique_paths",
    "dates_hash",
    "enqueue_ga4_outbox",
    "evaluate_definitions_for_day",
    "evaluate_quality_capabilities",
    "invalidate_scope_head",
    "issue_scope_proof",
    "known_zero_allowed",
    "lock_attribution_revision",
    "mark_ga4_outbox_done",
    "reconcile_unique_scope_proofs",
    "resolve_definition_day_status",
    "revoke_attribution",
    "scope_complete_for_day",
    "try_clear_lpv_head",
    "upsert_definition_date_status",
    "materialize_event_count_conversions_for_day",
    "write_conversion_daily_from_attribution",
    "write_conversion_daily_from_event_count",
]
