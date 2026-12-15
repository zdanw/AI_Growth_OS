"""PG-authoritative LLM quota reservations; Redis optional cache.

Authority: COUNT(OCCUPIED) under READ COMMITTED + advisory lock (T2).
Redis INCR/DECR is best-effort; redis_synced gates refund DECR.
No tombstone table (Phase 2).
"""

from __future__ import annotations

import hashlib
import json
import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol
from zoneinfo import ZoneInfo

from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError

SHANGHAI = ZoneInfo("Asia/Shanghai")

OCCUPIED_STATES_ALWAYS = frozenset({"reserved", "dispatched", "succeeded", "unknown"})
# failed is OCCUPIED only when attempt_count > 0

OCCUPIED_SQL_PREDICATE = (
    "state IN ('reserved', 'dispatched', 'succeeded', 'unknown') "
    "OR (state = 'failed' AND attempt_count > 0)"
)


def quota_bucket_shanghai(when: datetime | None = None) -> str:
    """8-digit yyyyMMdd in Asia/Shanghai for the reservation moment."""
    dt = when or datetime.now(tz=SHANGHAI)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=SHANGHAI)
    else:
        dt = dt.astimezone(SHANGHAI)
    return dt.strftime("%Y%m%d")


def llm_quota_key(site_id: uuid.UUID, purpose: str, quota_bucket: str) -> str:
    """Sole Redis quota key constructor — never recompute bucket from 'today'."""
    return f"llm_quota:{site_id}:{purpose}:{quota_bucket}"


def message_fingerprint(purpose: str, messages: list[dict[str, Any]]) -> str:
    canonical = json.dumps(
        {"purpose": purpose, "messages": messages},
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def is_occupied(state: str, attempt_count: int) -> bool:
    if state in OCCUPIED_STATES_ALWAYS:
        return True
    return state == "failed" and attempt_count > 0


@dataclass
class ReservationRow:
    site_id: uuid.UUID
    purpose: str
    logical_request_id: uuid.UUID
    fingerprint: str
    quota_bucket: str
    state: str = "reserved"
    attempt_count: int = 0
    result_ref: str | None = None
    error_code: str | None = None
    redis_synced: bool = False
    id: uuid.UUID = field(default_factory=uuid.uuid4)


@dataclass
class AdmitResult:
    admitted: bool
    row: ReservationRow
    duplicate: bool = False


@dataclass
class UsageEvent:
    site_id: uuid.UUID
    purpose: str
    logical_request_id: uuid.UUID
    provider_attempt_id: uuid.UUID
    attempt_no: int
    model: str
    status: str
    pricing_version: str
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None
    cost: float | None = None
    currency: str | None = None
    prompt_version: str | None = None
    duration_ms: int | None = None
    error_code: str | None = None
    id: uuid.UUID = field(default_factory=uuid.uuid4)


class ReservationLedger(Protocol):
    def get(
        self, site_id: uuid.UUID, purpose: str, logical_request_id: uuid.UUID
    ) -> ReservationRow | None: ...

    def insert_reserved(
        self,
        site_id: uuid.UUID,
        purpose: str,
        logical_request_id: uuid.UUID,
        fingerprint: str,
        quota_bucket: str,
    ) -> ReservationRow: ...

    def reserve_and_admit(
        self,
        *,
        site_id: uuid.UUID,
        purpose: str,
        logical_request_id: uuid.UUID,
        fingerprint: str,
        quota_bucket: str,
        limit: int,
    ) -> AdmitResult: ...

    def mark_redis_synced(
        self, site_id: uuid.UUID, purpose: str, logical_request_id: uuid.UUID, synced: bool
    ) -> None: ...

    def mark_dispatched(
        self, site_id: uuid.UUID, purpose: str, logical_request_id: uuid.UUID
    ) -> ReservationRow: ...

    def finalize(
        self,
        site_id: uuid.UUID,
        purpose: str,
        logical_request_id: uuid.UUID,
        *,
        state: str,
        result_ref: str | None = None,
        error_code: str | None = None,
    ) -> ReservationRow: ...

    def count_occupied(self, site_id: uuid.UUID, purpose: str, quota_bucket: str) -> int: ...

    def refund_if_refundable(
        self, site_id: uuid.UUID, purpose: str, logical_request_id: uuid.UUID
    ) -> ReservationRow | None: ...


class InMemoryReservationLedger:
    """Thread-safe ledger simulating UK + per-bucket advisory lock semantics."""

    def __init__(self) -> None:
        self._rows: dict[tuple[uuid.UUID, str, uuid.UUID], ReservationRow] = {}
        self._uk_lock = threading.Lock()
        self._bucket_locks: dict[tuple[uuid.UUID, str, str], threading.Lock] = {}
        self._bucket_locks_guard = threading.Lock()

    def _bucket_lock(self, site_id: uuid.UUID, purpose: str, bucket: str) -> threading.Lock:
        key = (site_id, purpose, bucket)
        with self._bucket_locks_guard:
            if key not in self._bucket_locks:
                self._bucket_locks[key] = threading.Lock()
            return self._bucket_locks[key]

    def get(
        self, site_id: uuid.UUID, purpose: str, logical_request_id: uuid.UUID
    ) -> ReservationRow | None:
        return self._rows.get((site_id, purpose, logical_request_id))

    def all_rows(self) -> list[ReservationRow]:
        return list(self._rows.values())

    def insert_reserved(
        self,
        site_id: uuid.UUID,
        purpose: str,
        logical_request_id: uuid.UUID,
        fingerprint: str,
        quota_bucket: str,
    ) -> ReservationRow:
        with self._uk_lock:
            key = (site_id, purpose, logical_request_id)
            if key in self._rows:
                raise ValueError("duplicate reservation UK")
            row = ReservationRow(
                site_id=site_id,
                purpose=purpose,
                logical_request_id=logical_request_id,
                fingerprint=fingerprint,
                quota_bucket=quota_bucket,
            )
            self._rows[key] = row
            return row

    def reserve_and_admit(
        self,
        *,
        site_id: uuid.UUID,
        purpose: str,
        logical_request_id: uuid.UUID,
        fingerprint: str,
        quota_bucket: str,
        limit: int,
    ) -> AdmitResult:
        # T1: INSERT only under UK lock (no Redis)
        with self._uk_lock:
            key = (site_id, purpose, logical_request_id)
            existing = self._rows.get(key)
            if existing is not None:
                return AdmitResult(admitted=False, row=existing, duplicate=True)
            row = ReservationRow(
                site_id=site_id,
                purpose=purpose,
                logical_request_id=logical_request_id,
                fingerprint=fingerprint,
                quota_bucket=quota_bucket,
            )
            self._rows[key] = row

        # T2: bucket lock + COUNT (separate from insert)
        with self._bucket_lock(site_id, purpose, quota_bucket):
            occupied = self.count_occupied(site_id, purpose, quota_bucket)
            if occupied <= limit:
                return AdmitResult(admitted=True, row=row, duplicate=False)
            row.state = "failed"
            row.error_code = "llm_quota_exceeded"
            return AdmitResult(admitted=False, row=row, duplicate=False)

    def mark_redis_synced(
        self, site_id: uuid.UUID, purpose: str, logical_request_id: uuid.UUID, synced: bool
    ) -> None:
        row = self._rows[(site_id, purpose, logical_request_id)]
        row.redis_synced = synced

    def mark_dispatched(
        self, site_id: uuid.UUID, purpose: str, logical_request_id: uuid.UUID
    ) -> ReservationRow:
        row = self._rows[(site_id, purpose, logical_request_id)]
        row.state = "dispatched"
        row.attempt_count = row.attempt_count + 1
        return row

    def finalize(
        self,
        site_id: uuid.UUID,
        purpose: str,
        logical_request_id: uuid.UUID,
        *,
        state: str,
        result_ref: str | None = None,
        error_code: str | None = None,
    ) -> ReservationRow:
        row = self._rows[(site_id, purpose, logical_request_id)]
        row.state = state
        row.result_ref = result_ref
        row.error_code = error_code
        return row

    def count_occupied(self, site_id: uuid.UUID, purpose: str, quota_bucket: str) -> int:
        n = 0
        for row in self._rows.values():
            if (
                row.site_id == site_id
                and row.purpose == purpose
                and row.quota_bucket == quota_bucket
                and is_occupied(row.state, row.attempt_count)
            ):
                n += 1
        return n

    def refund_if_refundable(
        self, site_id: uuid.UUID, purpose: str, logical_request_id: uuid.UUID
    ) -> ReservationRow | None:
        row = self._rows.get((site_id, purpose, logical_request_id))
        if row is None:
            return None
        if row.state != "reserved" or row.attempt_count != 0:
            return None
        row.state = "failed"
        row.error_code = row.error_code or "refunded"
        return row


class PostgresReservationLedger:
    """Production-shaped ledger using raw SQL (ORM arrives in T3)."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def get(
        self, site_id: uuid.UUID, purpose: str, logical_request_id: uuid.UUID
    ) -> ReservationRow | None:
        with self._engine.connect() as conn:
            rec = conn.execute(
                text(
                    """
                    SELECT site_id, purpose, logical_request_id, fingerprint, quota_bucket,
                           state, attempt_count, result_ref, error_code, redis_synced, id
                    FROM llm_reservations
                    WHERE site_id=:site_id AND purpose=:purpose
                      AND logical_request_id=:logical_request_id
                    """
                ),
                {
                    "site_id": site_id,
                    "purpose": purpose,
                    "logical_request_id": logical_request_id,
                },
            ).mappings().first()
        return self._to_row(rec) if rec else None

    def insert_reserved(
        self,
        site_id: uuid.UUID,
        purpose: str,
        logical_request_id: uuid.UUID,
        fingerprint: str,
        quota_bucket: str,
    ) -> ReservationRow:
        rid = uuid.uuid4()
        with self._engine.begin() as conn:
            conn.execute(
                text(
                    """
                    INSERT INTO llm_reservations
                      (id, site_id, purpose, logical_request_id, fingerprint, quota_bucket,
                       state, attempt_count, redis_synced)
                    VALUES
                      (:id, :site_id, :purpose, :logical_request_id, :fingerprint, :quota_bucket,
                       'reserved', 0, false)
                    """
                ),
                {
                    "id": rid,
                    "site_id": site_id,
                    "purpose": purpose,
                    "logical_request_id": logical_request_id,
                    "fingerprint": fingerprint,
                    "quota_bucket": quota_bucket,
                },
            )
        return ReservationRow(
            id=rid,
            site_id=site_id,
            purpose=purpose,
            logical_request_id=logical_request_id,
            fingerprint=fingerprint,
            quota_bucket=quota_bucket,
        )

    def reserve_and_admit(
        self,
        *,
        site_id: uuid.UUID,
        purpose: str,
        logical_request_id: uuid.UUID,
        fingerprint: str,
        quota_bucket: str,
        limit: int,
    ) -> AdmitResult:
        # T1: INSERT; UK conflict → duplicate
        try:
            row = self.insert_reserved(
                site_id, purpose, logical_request_id, fingerprint, quota_bucket
            )
        except IntegrityError:
            existing = self.get(site_id, purpose, logical_request_id)
            assert existing is not None
            return AdmitResult(admitted=False, row=existing, duplicate=True)

        # T2: READ COMMITTED + advisory lock + separate COUNT statement
        with self._engine.connect() as conn:
            conn = conn.execution_options(isolation_level="READ COMMITTED")
            with conn.begin():
                # Command 1: lock
                conn.execute(
                    text(
                        "SELECT pg_advisory_xact_lock("
                        "hashtextextended(CAST(:k AS text), 0))"
                    ),
                    {"k": f"{site_id}|{purpose}|{quota_bucket}"},
                )
                # Command 2: COUNT (must be a separate statement)
                occupied = conn.execute(
                    text(
                        f"""
                        SELECT COUNT(*) FROM llm_reservations
                        WHERE site_id=:site_id AND purpose=:purpose
                          AND quota_bucket=:quota_bucket
                          AND ({OCCUPIED_SQL_PREDICATE})
                        """
                    ),
                    {
                        "site_id": site_id,
                        "purpose": purpose,
                        "quota_bucket": quota_bucket,
                    },
                ).scalar_one()
                if occupied <= limit:
                    return AdmitResult(admitted=True, row=row, duplicate=False)
                conn.execute(
                    text(
                        """
                        UPDATE llm_reservations
                        SET state='failed', error_code='llm_quota_exceeded',
                            updated_at=now(), terminal_at=now()
                        WHERE site_id=:site_id AND purpose=:purpose
                          AND logical_request_id=:logical_request_id
                        """
                    ),
                    {
                        "site_id": site_id,
                        "purpose": purpose,
                        "logical_request_id": logical_request_id,
                    },
                )
        row.state = "failed"
        row.error_code = "llm_quota_exceeded"
        return AdmitResult(admitted=False, row=row, duplicate=False)

    def mark_redis_synced(
        self, site_id: uuid.UUID, purpose: str, logical_request_id: uuid.UUID, synced: bool
    ) -> None:
        with self._engine.begin() as conn:
            conn.execute(
                text(
                    """
                    UPDATE llm_reservations SET redis_synced=:synced, updated_at=now()
                    WHERE site_id=:site_id AND purpose=:purpose
                      AND logical_request_id=:logical_request_id
                    """
                ),
                {
                    "synced": synced,
                    "site_id": site_id,
                    "purpose": purpose,
                    "logical_request_id": logical_request_id,
                },
            )

    def mark_dispatched(
        self, site_id: uuid.UUID, purpose: str, logical_request_id: uuid.UUID
    ) -> ReservationRow:
        with self._engine.begin() as conn:
            conn.execute(
                text(
                    """
                    UPDATE llm_reservations
                    SET state='dispatched', attempt_count=attempt_count+1, updated_at=now()
                    WHERE site_id=:site_id AND purpose=:purpose
                      AND logical_request_id=:logical_request_id
                    """
                ),
                {
                    "site_id": site_id,
                    "purpose": purpose,
                    "logical_request_id": logical_request_id,
                },
            )
        row = self.get(site_id, purpose, logical_request_id)
        assert row is not None
        return row

    def finalize(
        self,
        site_id: uuid.UUID,
        purpose: str,
        logical_request_id: uuid.UUID,
        *,
        state: str,
        result_ref: str | None = None,
        error_code: str | None = None,
    ) -> ReservationRow:
        with self._engine.begin() as conn:
            conn.execute(
                text(
                    """
                    UPDATE llm_reservations
                    SET state=:state, result_ref=:result_ref, error_code=:error_code,
                        updated_at=now(), terminal_at=now()
                    WHERE site_id=:site_id AND purpose=:purpose
                      AND logical_request_id=:logical_request_id
                    """
                ),
                {
                    "state": state,
                    "result_ref": result_ref,
                    "error_code": error_code,
                    "site_id": site_id,
                    "purpose": purpose,
                    "logical_request_id": logical_request_id,
                },
            )
        row = self.get(site_id, purpose, logical_request_id)
        assert row is not None
        return row

    def count_occupied(self, site_id: uuid.UUID, purpose: str, quota_bucket: str) -> int:
        with self._engine.connect() as conn:
            return int(
                conn.execute(
                    text(
                        f"""
                        SELECT COUNT(*) FROM llm_reservations
                        WHERE site_id=:site_id AND purpose=:purpose
                          AND quota_bucket=:quota_bucket
                          AND ({OCCUPIED_SQL_PREDICATE})
                        """
                    ),
                    {
                        "site_id": site_id,
                        "purpose": purpose,
                        "quota_bucket": quota_bucket,
                    },
                ).scalar_one()
            )

    def refund_if_refundable(
        self, site_id: uuid.UUID, purpose: str, logical_request_id: uuid.UUID
    ) -> ReservationRow | None:
        with self._engine.begin() as conn:
            rec = conn.execute(
                text(
                    """
                    UPDATE llm_reservations
                    SET state='failed', error_code=COALESCE(error_code, 'refunded'),
                        updated_at=now(), terminal_at=now()
                    WHERE site_id=:site_id AND purpose=:purpose
                      AND logical_request_id=:logical_request_id
                      AND state='reserved' AND attempt_count=0
                    RETURNING site_id, purpose, logical_request_id, fingerprint, quota_bucket,
                              state, attempt_count, result_ref, error_code, redis_synced, id
                    """
                ),
                {
                    "site_id": site_id,
                    "purpose": purpose,
                    "logical_request_id": logical_request_id,
                },
            ).mappings().first()
        return self._to_row(rec) if rec else None

    @staticmethod
    def _to_row(rec: Any) -> ReservationRow:
        return ReservationRow(
            id=rec["id"],
            site_id=rec["site_id"],
            purpose=rec["purpose"],
            logical_request_id=rec["logical_request_id"],
            fingerprint=rec["fingerprint"],
            quota_bucket=rec["quota_bucket"],
            state=rec["state"],
            attempt_count=rec["attempt_count"],
            result_ref=rec["result_ref"],
            error_code=rec["error_code"],
            redis_synced=rec["redis_synced"],
        )


class InMemoryUsageSink:
    def __init__(self) -> None:
        self.events: list[UsageEvent] = []
        self._lock = threading.Lock()

    def record(self, event: UsageEvent) -> None:
        with self._lock:
            self.events.append(event)

    def list_for(self, logical_request_id: uuid.UUID) -> list[UsageEvent]:
        return [e for e in self.events if e.logical_request_id == logical_request_id]


class PostgresUsageSink:
    """Append-only writer for llm_usage_events (table from T3 migration)."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def record(self, event: UsageEvent) -> None:
        with self._engine.begin() as conn:
            conn.execute(
                text(
                    """
                    INSERT INTO llm_usage_events
                      (id, site_id, purpose, logical_request_id, provider_attempt_id,
                       attempt_no, model, prompt_tokens, completion_tokens, total_tokens,
                       cost, currency, pricing_version, prompt_version, duration_ms,
                       status, error_code)
                    VALUES
                      (:id, :site_id, :purpose, :logical_request_id, :provider_attempt_id,
                       :attempt_no, :model, :prompt_tokens, :completion_tokens, :total_tokens,
                       :cost, :currency, :pricing_version, :prompt_version, :duration_ms,
                       :status, :error_code)
                    """
                ),
                {
                    "id": event.id,
                    "site_id": event.site_id,
                    "purpose": event.purpose,
                    "logical_request_id": event.logical_request_id,
                    "provider_attempt_id": event.provider_attempt_id,
                    "attempt_no": event.attempt_no,
                    "model": event.model,
                    "prompt_tokens": event.prompt_tokens,
                    "completion_tokens": event.completion_tokens,
                    "total_tokens": event.total_tokens,
                    "cost": event.cost,
                    "currency": event.currency,
                    "pricing_version": event.pricing_version,
                    "prompt_version": event.prompt_version,
                    "duration_ms": event.duration_ms,
                    "status": event.status,
                    "error_code": event.error_code,
                },
            )

    def list_for(self, logical_request_id: uuid.UUID) -> list[UsageEvent]:
        with self._engine.connect() as conn:
            rows = conn.execute(
                text(
                    """
                    SELECT id, site_id, purpose, logical_request_id, provider_attempt_id,
                           attempt_no, model, prompt_tokens, completion_tokens, total_tokens,
                           cost, currency, pricing_version, prompt_version, duration_ms,
                           status, error_code
                    FROM llm_usage_events
                    WHERE logical_request_id = :lid
                    ORDER BY created_at
                    """
                ),
                {"lid": logical_request_id},
            ).mappings().all()
        return [
            UsageEvent(
                id=r["id"],
                site_id=r["site_id"],
                purpose=r["purpose"],
                logical_request_id=r["logical_request_id"],
                provider_attempt_id=r["provider_attempt_id"],
                attempt_no=r["attempt_no"],
                model=r["model"],
                prompt_tokens=r["prompt_tokens"],
                completion_tokens=r["completion_tokens"],
                total_tokens=r["total_tokens"],
                cost=float(r["cost"]) if r["cost"] is not None else None,
                currency=r["currency"],
                pricing_version=r["pricing_version"],
                prompt_version=r["prompt_version"],
                duration_ms=r["duration_ms"],
                status=r["status"],
                error_code=r["error_code"],
            )
            for r in rows
        ]


class InMemoryResultStore:
    def __init__(self) -> None:
        self._data: dict[str, dict[str, Any]] = {}

    def save(self, result_ref: str, payload: dict[str, Any]) -> None:
        self._data[result_ref] = payload

    def load(self, result_ref: str) -> dict[str, Any] | None:
        return self._data.get(result_ref)


__all__ = [
    "AdmitResult",
    "InMemoryReservationLedger",
    "InMemoryResultStore",
    "InMemoryUsageSink",
    "OCCUPIED_SQL_PREDICATE",
    "PostgresReservationLedger",
    "PostgresUsageSink",
    "ReservationRow",
    "UsageEvent",
    "is_occupied",
    "llm_quota_key",
    "message_fingerprint",
    "quota_bucket_shanghai",
]
