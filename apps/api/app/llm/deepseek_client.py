"""DeepSeek LLM Provider — sole Phase-2 LLM egress (see LLM_PROVIDER_CONTRACT)."""

from __future__ import annotations

import socket
import time
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable, Protocol
from urllib.parse import urlparse

import httpx

from app.llm.usage_limits import (
    InMemoryReservationLedger,
    InMemoryResultStore,
    InMemoryUsageSink,
    ReservationRow,
    UsageEvent,
    llm_quota_key,
    message_fingerprint,
    quota_bucket_shanghai,
)

ALLOWED_BASE_HOSTS = frozenset({"api.deepseek.com"})
MODEL_NAME = "deepseek-chat"
PURPOSE_TEMPERATURE = {"suggestion": 0.3, "chat": 0.5}
PURPOSE_MAX_TOKENS = {"suggestion": 2000, "chat": 3000}
RETRY_BACKOFF_SECONDS = (2.0, 8.0)
MAX_ATTEMPTS = 3

EGRESS_FORBIDDEN_MARKERS = (
    "evidence_snapshot_json",
    "crawl_urls",
    "oauth_token",
    "refresh_token",
    "client_secret",
    "ga4_user",
    "raw html",
    "<html",
)


class LLMError(Exception):
    error_code: str = "llm_error"
    http_status: int = 500

    def __init__(self, message: str = "", *, error_code: str | None = None) -> None:
        super().__init__(message or self.error_code)
        if error_code:
            self.error_code = error_code


class LLMQuotaExceeded(LLMError):
    error_code = "llm_quota_exceeded"
    http_status = 429


class LLMConcurrencyExceeded(LLMError):
    error_code = "llm_concurrency_exceeded"
    http_status = 429


class LLMRequestConflict(LLMError):
    error_code = "llm_request_conflict"
    http_status = 409


class LLMRequestInProgress(LLMError):
    error_code = "llm_request_in_progress"
    http_status = 409


class LLMResultExpired(LLMError):
    error_code = "llm_result_expired"
    http_status = 409


class LLMEgressBlocked(LLMError):
    error_code = "llm_egress_blocked"
    http_status = 403


class LLMUnavailable(LLMError):
    error_code = "llm_unavailable"
    http_status = 503


@dataclass
class LLMResult:
    content: str | None
    status: str  # ok | failed | unknown
    logical_request_id: uuid.UUID
    error_code: str | None = None
    usage_event_ids: list[uuid.UUID] | None = None


class AuditSink(Protocol):
    def record(
        self,
        action: str,
        *,
        site_id: uuid.UUID | None = None,
        payload: dict[str, Any] | None = None,
    ) -> None: ...


class _NullAudit:
    def record(self, action: str, *, site_id=None, payload=None) -> None:
        return None


class _NullRedis:
    def incrby(self, key: str, amount: int = 1) -> int:
        raise ConnectionError("redis not configured")

    def decrby(self, key: str, amount: int = 1) -> int:
        raise ConnectionError("redis not configured")

    def get(self, key: str):
        raise ConnectionError("redis not configured")

    def set(self, key: str, value: Any, ex: int | None = None) -> bool:
        raise ConnectionError("redis not configured")


def _ip_allowed_for_egress(ip_str: str, *, allowlist: frozenset[str]) -> bool:
    """Public IPs always OK; non-public OK only when explicitly allowlisted (fake-IP proxy)."""
    from app.services.safe_http import is_blocked_ip

    return not is_blocked_ip(ip_str, allowlist=allowlist or None)


class DeepSeekLLMProvider:
    def __init__(
        self,
        *,
        api_key: str,
        base_url: str = "https://api.deepseek.com",
        chat_daily_limit: int = 50,
        suggestion_daily_limit: int = 20,
        pricing_version: str = "deepseek-chat-v1",
        redis_client: Any | None = None,
        http_client: httpx.Client | None = None,
        audit: AuditSink | None = None,
        clock: Callable[[], datetime] | None = None,
        ledger: Any | None = None,
        usage_sink: Any | None = None,
        result_store: Any | None = None,
        sleep: Callable[[float], None] | None = None,
        resolve_host: Callable[[str], list[str]] | None = None,
        egress_ip_allowlist: frozenset[str] | set[str] | list[str] | None = None,
        concurrency_per_site: int = 2,
        concurrency_global: int = 8,
    ) -> None:
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.chat_daily_limit = chat_daily_limit
        self.suggestion_daily_limit = suggestion_daily_limit
        self.pricing_version = pricing_version
        self.redis = redis_client if redis_client is not None else _NullRedis()
        self.http_client = http_client or httpx.Client(
            timeout=httpx.Timeout(10.0, read=60.0),
            follow_redirects=False,
        )
        self.audit = audit or _NullAudit()
        self.clock = clock or (lambda: datetime.now())
        self.ledger = ledger or InMemoryReservationLedger()
        self.usage_sink = usage_sink or InMemoryUsageSink()
        self.result_store = result_store or InMemoryResultStore()
        self.sleep = sleep or time.sleep
        self.resolve_host = resolve_host or self._default_resolve
        self.egress_ip_allowlist = frozenset(egress_ip_allowlist or ())
        self.concurrency_per_site = concurrency_per_site
        self.concurrency_global = concurrency_global
        self._inflight_site: dict[uuid.UUID, int] = {}
        self._inflight_global = 0
        self._inflight_lock = __import__("threading").Lock()

    @staticmethod
    def _default_resolve(host: str) -> list[str]:
        infos = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        ips: list[str] = []
        for info in infos:
            ips.append(info[4][0])
        return sorted(set(ips))

    def _limit_for(self, purpose: str) -> int:
        if purpose == "chat":
            return self.chat_daily_limit
        if purpose == "suggestion":
            return self.suggestion_daily_limit
        raise ValueError(f"unsupported purpose: {purpose}")

    def _assert_egress_host(self, site_id: uuid.UUID, logical_request_id: uuid.UUID) -> None:
        parsed = urlparse(self.base_url)
        host = (parsed.hostname or "").lower()
        if parsed.scheme != "https" or (parsed.port not in (None, 443)):
            self.audit.record(
                "llm.egress_blocked",
                site_id=site_id,
                payload={
                    "purpose": None,
                    "logical_request_id": str(logical_request_id),
                    "reason": "non_https_or_port",
                    "status": "blocked",
                    "host": host,
                },
            )
            raise LLMEgressBlocked("base_url must be https://...:443")
        if host not in ALLOWED_BASE_HOSTS:
            self.audit.record(
                "llm.egress_blocked",
                site_id=site_id,
                payload={
                    "purpose": None,
                    "logical_request_id": str(logical_request_id),
                    "reason": "host_not_allowlisted",
                    "status": "blocked",
                    "host": host,
                },
            )
            raise LLMEgressBlocked(f"host not allowlisted: {host}")
        ips = self.resolve_host(host)
        if not ips or any(
            not _ip_allowed_for_egress(ip, allowlist=self.egress_ip_allowlist) for ip in ips
        ):
            self.audit.record(
                "llm.egress_blocked",
                site_id=site_id,
                payload={
                    "purpose": None,
                    "logical_request_id": str(logical_request_id),
                    "reason": "private_or_metadata_ip",
                    "status": "blocked",
                    "host": host,
                    "resolved_ips": ips,
                },
            )
            raise LLMEgressBlocked("resolved to non-public address")

    def _assert_egress_payload(
        self,
        site_id: uuid.UUID,
        purpose: str,
        logical_request_id: uuid.UUID,
        messages: list[dict[str, Any]],
    ) -> None:
        blob = " ".join(str(m.get("content", "")) for m in messages).lower()
        for marker in EGRESS_FORBIDDEN_MARKERS:
            if marker.lower() in blob:
                self.audit.record(
                    "llm.egress_blocked",
                    site_id=site_id,
                    payload={
                        "purpose": purpose,
                        "logical_request_id": str(logical_request_id),
                        "reason": f"forbidden_marker:{marker}",
                        "status": "blocked",
                    },
                )
                raise LLMEgressBlocked(f"egress blocked: {marker}")

    def _acquire_concurrency(self, site_id: uuid.UUID) -> None:
        with self._inflight_lock:
            site_n = self._inflight_site.get(site_id, 0)
            if site_n >= self.concurrency_per_site or self._inflight_global >= self.concurrency_global:
                raise LLMConcurrencyExceeded()
            self._inflight_site[site_id] = site_n + 1
            self._inflight_global += 1

    def _release_concurrency(self, site_id: uuid.UUID) -> None:
        with self._inflight_lock:
            site_n = self._inflight_site.get(site_id, 0)
            if site_n <= 1:
                self._inflight_site.pop(site_id, None)
            else:
                self._inflight_site[site_id] = site_n - 1
            self._inflight_global = max(0, self._inflight_global - 1)

    def _best_effort_redis_incr(
        self,
        *,
        site_id: uuid.UUID,
        purpose: str,
        logical_request_id: uuid.UUID,
        quota_bucket: str,
    ) -> bool:
        key = llm_quota_key(site_id, purpose, quota_bucket)
        try:
            self.redis.incrby(key, 1)
            self.ledger.mark_redis_synced(site_id, purpose, logical_request_id, True)
            return True
        except Exception:
            self.audit.record(
                "llm.redis_sync_failed",
                site_id=site_id,
                payload={
                    "logical_request_id": str(logical_request_id),
                    "op": "incrby",
                    "quota_bucket": quota_bucket,
                },
            )
            return False

    def _best_effort_redis_decr(self, *, site_id: uuid.UUID, purpose: str, quota_bucket: str) -> None:
        key = llm_quota_key(site_id, purpose, quota_bucket)
        try:
            self.redis.decrby(key, 1)
        except Exception:
            self.audit.record(
                "llm.redis_sync_failed",
                site_id=site_id,
                payload={
                    "logical_request_id": None,
                    "op": "decrby",
                    "quota_bucket": quota_bucket,
                },
            )

    def rebuild_quota_cache(
        self, *, site_id: uuid.UUID, purpose: str, quota_bucket: str
    ) -> int:
        occupied = self.ledger.count_occupied(site_id, purpose, quota_bucket)
        key = llm_quota_key(site_id, purpose, quota_bucket)
        try:
            self.redis.set(key, occupied)
        except Exception:
            self.audit.record(
                "llm.redis_sync_failed",
                site_id=site_id,
                payload={
                    "logical_request_id": None,
                    "op": "rebuild_set",
                    "quota_bucket": quota_bucket,
                },
            )
        return occupied

    def refund(
        self,
        *,
        site_id: uuid.UUID,
        purpose: str,
        logical_request_id: uuid.UUID,
        reason: str,
    ) -> bool:
        row = self.ledger.get(site_id, purpose, logical_request_id)
        if row is None:
            return False
        was_synced = row.redis_synced
        refunded = self.ledger.refund_if_refundable(site_id, purpose, logical_request_id)
        if refunded is None:
            return False
        if was_synced:
            self._best_effort_redis_decr(
                site_id=site_id, purpose=purpose, quota_bucket=refunded.quota_bucket
            )
        self.audit.record(
            "llm.reservation.refunded",
            site_id=site_id,
            payload={
                "logical_request_id": str(logical_request_id),
                "quota_bucket": refunded.quota_bucket,
                "redis_synced": was_synced,
                "reason": reason,
            },
        )
        return True

    def _handle_duplicate(
        self,
        *,
        site_id: uuid.UUID,
        purpose: str,
        logical_request_id: uuid.UUID,
        fingerprint: str,
        existing: ReservationRow,
    ) -> LLMResult:
        if existing.fingerprint != fingerprint:
            raise LLMRequestConflict("fingerprint mismatch")
        if existing.state in {"reserved", "dispatched"}:
            raise LLMRequestInProgress()
        if existing.state == "succeeded":
            if not existing.result_ref:
                raise LLMResultExpired()
            payload = self.result_store.load(existing.result_ref)
            if payload is None:
                raise LLMResultExpired()
            return LLMResult(
                content=payload.get("content"),
                status="ok",
                logical_request_id=logical_request_id,
            )
        if existing.state == "failed":
            return LLMResult(
                content=None,
                status="failed",
                logical_request_id=logical_request_id,
                error_code=existing.error_code,
            )
        # unknown
        return LLMResult(
            content=None,
            status="unknown",
            logical_request_id=logical_request_id,
            error_code=existing.error_code or "llm_unknown",
        )

    def _record_usage(
        self,
        *,
        site_id: uuid.UUID,
        purpose: str,
        logical_request_id: uuid.UUID,
        attempt_no: int,
        status: str,
        prompt_tokens: int | None,
        completion_tokens: int | None,
        total_tokens: int | None,
        duration_ms: int | None,
        error_code: str | None,
    ) -> UsageEvent:
        event = UsageEvent(
            site_id=site_id,
            purpose=purpose,
            logical_request_id=logical_request_id,
            provider_attempt_id=uuid.uuid4(),
            attempt_no=attempt_no,
            model=MODEL_NAME,
            status=status,
            pricing_version=self.pricing_version,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            duration_ms=duration_ms,
            error_code=error_code,
            cost=0.0 if status == "unknown" else None,
        )
        self.usage_sink.record(event)
        return event

    def _physical_call(
        self,
        *,
        site_id: uuid.UUID,
        purpose: str,
        logical_request_id: uuid.UUID,
        messages: list[dict[str, Any]],
    ) -> LLMResult:
        url = f"{self.base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        body = {
            "model": MODEL_NAME,
            "messages": messages,
            "temperature": PURPOSE_TEMPERATURE[purpose],
            "max_tokens": PURPOSE_MAX_TOKENS[purpose],
        }
        last_error: str | None = None
        saw_unknown = False
        usage_ids: list[uuid.UUID] = []

        for attempt_no in range(1, MAX_ATTEMPTS + 1):
            started = time.perf_counter()
            try:
                response = self.http_client.post(url, headers=headers, json=body)
            except (httpx.TimeoutException, httpx.NetworkError, httpx.TransportError) as exc:
                duration_ms = int((time.perf_counter() - started) * 1000)
                # Ambiguous / network → unknown for timeout; connect often failed
                status = "unknown" if isinstance(exc, httpx.TimeoutException) else "unknown"
                saw_unknown = True
                event = self._record_usage(
                    site_id=site_id,
                    purpose=purpose,
                    logical_request_id=logical_request_id,
                    attempt_no=attempt_no,
                    status=status,
                    prompt_tokens=None,
                    completion_tokens=None,
                    total_tokens=None,
                    duration_ms=duration_ms,
                    error_code=type(exc).__name__,
                )
                usage_ids.append(event.id)
                last_error = type(exc).__name__
                if attempt_no < MAX_ATTEMPTS:
                    self.sleep(RETRY_BACKOFF_SECONDS[attempt_no - 1])
                    continue
                break

            duration_ms = int((time.perf_counter() - started) * 1000)
            if response.status_code == 200:
                data = response.json()
                content = data["choices"][0]["message"]["content"]
                usage = data.get("usage") or {}
                event = self._record_usage(
                    site_id=site_id,
                    purpose=purpose,
                    logical_request_id=logical_request_id,
                    attempt_no=attempt_no,
                    status="ok",
                    prompt_tokens=usage.get("prompt_tokens"),
                    completion_tokens=usage.get("completion_tokens"),
                    total_tokens=usage.get("total_tokens"),
                    duration_ms=duration_ms,
                    error_code=None,
                )
                usage_ids.append(event.id)
                result_ref = f"llm:{logical_request_id}"
                try:
                    self.result_store.save(result_ref, {"content": content, "status": "ok"})
                except Exception:
                    self.ledger.finalize(
                        site_id,
                        purpose,
                        logical_request_id,
                        state="unknown",
                        error_code="llm_result_persist_failed",
                    )
                    raise LLMUnavailable(
                        "result persist failed",
                        error_code="llm_result_persist_failed",
                    ) from None
                self.ledger.finalize(
                    site_id,
                    purpose,
                    logical_request_id,
                    state="succeeded",
                    result_ref=result_ref,
                )
                return LLMResult(
                    content=content,
                    status="ok",
                    logical_request_id=logical_request_id,
                    usage_event_ids=usage_ids,
                )

            # 4xx (except 429): no retry
            if 400 <= response.status_code < 500 and response.status_code != 429:
                event = self._record_usage(
                    site_id=site_id,
                    purpose=purpose,
                    logical_request_id=logical_request_id,
                    attempt_no=attempt_no,
                    status="failed",
                    prompt_tokens=0,
                    completion_tokens=0,
                    total_tokens=0,
                    duration_ms=duration_ms,
                    error_code=f"http_{response.status_code}",
                )
                usage_ids.append(event.id)
                self.ledger.finalize(
                    site_id,
                    purpose,
                    logical_request_id,
                    state="failed",
                    error_code=f"http_{response.status_code}",
                )
                raise LLMUnavailable(
                    f"provider http {response.status_code}",
                    error_code=f"http_{response.status_code}",
                )

            # 429 / 5xx → retry
            event = self._record_usage(
                site_id=site_id,
                purpose=purpose,
                logical_request_id=logical_request_id,
                attempt_no=attempt_no,
                status="failed",
                prompt_tokens=0,
                completion_tokens=0,
                total_tokens=0,
                duration_ms=duration_ms,
                error_code=f"http_{response.status_code}",
            )
            usage_ids.append(event.id)
            last_error = f"http_{response.status_code}"
            if attempt_no < MAX_ATTEMPTS:
                self.sleep(RETRY_BACKOFF_SECONDS[attempt_no - 1])
                continue
            break

        terminal = "unknown" if saw_unknown else "failed"
        self.ledger.finalize(
            site_id,
            purpose,
            logical_request_id,
            state=terminal,
            error_code=last_error,
        )
        self.audit.record(
            "llm.degraded",
            site_id=site_id,
            payload={
                "purpose": purpose,
                "logical_request_id": str(logical_request_id),
                "reason": last_error,
                "status": terminal,
            },
        )
        raise LLMUnavailable(last_error or "provider failed", error_code=last_error or "llm_unavailable")

    def complete(
        self,
        site_id: uuid.UUID,
        purpose: str,
        logical_request_id: uuid.UUID,
        messages: list[dict[str, Any]],
        **_: Any,
    ) -> LLMResult:
        if purpose not in {"chat", "suggestion"}:
            raise ValueError("purpose must be chat or suggestion")

        self._assert_egress_host(site_id, logical_request_id)
        self._assert_egress_payload(site_id, purpose, logical_request_id, messages)

        fingerprint = message_fingerprint(purpose, messages)
        existing = self.ledger.get(site_id, purpose, logical_request_id)
        if existing is not None:
            return self._handle_duplicate(
                site_id=site_id,
                purpose=purpose,
                logical_request_id=logical_request_id,
                fingerprint=fingerprint,
                existing=existing,
            )

        quota_bucket = quota_bucket_shanghai(self.clock())
        limit = self._limit_for(purpose)

        self._acquire_concurrency(site_id)
        try:
            admit = self.ledger.reserve_and_admit(
                site_id=site_id,
                purpose=purpose,
                logical_request_id=logical_request_id,
                fingerprint=fingerprint,
                quota_bucket=quota_bucket,
                limit=limit,
            )
            if admit.duplicate:
                return self._handle_duplicate(
                    site_id=site_id,
                    purpose=purpose,
                    logical_request_id=logical_request_id,
                    fingerprint=fingerprint,
                    existing=admit.row,
                )
            if not admit.admitted:
                self.audit.record(
                    "llm.quota_rejected",
                    site_id=site_id,
                    payload={
                        "purpose": purpose,
                        "logical_request_id": str(logical_request_id),
                        "reason": "count_occupied_exceeds_limit",
                        "status": "rejected",
                    },
                )
                raise LLMQuotaExceeded()

            # Lock-out Redis best-effort (never blocks call)
            self._best_effort_redis_incr(
                site_id=site_id,
                purpose=purpose,
                logical_request_id=logical_request_id,
                quota_bucket=quota_bucket,
            )

            # Write-ahead dispatch commit
            self.ledger.mark_dispatched(site_id, purpose, logical_request_id)

            return self._physical_call(
                site_id=site_id,
                purpose=purpose,
                logical_request_id=logical_request_id,
                messages=messages,
            )
        finally:
            self._release_concurrency(site_id)


__all__ = [
    "DeepSeekLLMProvider",
    "LLMConcurrencyExceeded",
    "LLMEgressBlocked",
    "LLMError",
    "LLMQuotaExceeded",
    "LLMRequestConflict",
    "LLMRequestInProgress",
    "LLMResult",
    "LLMResultExpired",
    "LLMUnavailable",
]
