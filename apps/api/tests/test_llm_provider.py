"""Task 1: DeepSeek LLM Provider + PG-authoritative quota (matrix C1–C15)."""

from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable
from zoneinfo import ZoneInfo

import httpx
import pytest
from sqlalchemy import create_engine, text

from tests.postgres_support import DATABASE_URL, POSTGRES_SKIP_REASON, postgres_available

requires_postgres = pytest.mark.skipif(not postgres_available(), reason=POSTGRES_SKIP_REASON)

SHANGHAI = ZoneInfo("Asia/Shanghai")


# ---------------------------------------------------------------------------
# Fakes / harness
# ---------------------------------------------------------------------------


@dataclass
class AuditEvent:
    action: str
    payload: dict[str, Any]
    site_id: uuid.UUID | None = None


@dataclass
class FakeAudit:
    events: list[AuditEvent] = field(default_factory=list)

    def record(
        self,
        action: str,
        *,
        site_id: uuid.UUID | None = None,
        payload: dict[str, Any] | None = None,
    ) -> None:
        self.events.append(AuditEvent(action=action, payload=payload or {}, site_id=site_id))

    def of(self, action: str) -> list[AuditEvent]:
        return [e for e in self.events if e.action == action]


class FakeRedis:
    """Minimal Redis surface for quota INCRBY/DECRBY/GET/SET."""

    def __init__(self, *, fail_ops: set[str] | None = None) -> None:
        self.data: dict[str, int] = {}
        self.fail_ops = fail_ops or set()
        self.ops: list[tuple[str, str, int | None]] = []

    def incrby(self, key: str, amount: int = 1) -> int:
        self.ops.append(("incrby", key, amount))
        if "incrby" in self.fail_ops:
            raise ConnectionError("redis incrby unavailable")
        self.data[key] = int(self.data.get(key, 0)) + amount
        return self.data[key]

    def decrby(self, key: str, amount: int = 1) -> int:
        self.ops.append(("decrby", key, amount))
        if "decrby" in self.fail_ops:
            raise ConnectionError("redis decrby unavailable")
        self.data[key] = int(self.data.get(key, 0)) - amount
        return self.data[key]

    def get(self, key: str) -> bytes | None:
        if "get" in self.fail_ops:
            raise ConnectionError("redis get unavailable")
        if key not in self.data:
            return None
        return str(self.data[key]).encode()

    def set(self, key: str, value: Any, ex: int | None = None) -> bool:
        self.ops.append(("set", key, None))
        if "set" in self.fail_ops:
            raise ConnectionError("redis set unavailable")
        self.data[key] = int(value)
        return True

    def delete(self, *keys: str) -> int:
        n = 0
        for k in keys:
            if k in self.data:
                del self.data[k]
                n += 1
        return n


@dataclass
class ScriptedTransport:
    """httpx-compatible transport driven by a response script."""

    responses: list[httpx.Response | Exception]
    requests: list[httpx.Request] = field(default_factory=list)

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if not self.responses:
            raise RuntimeError("no scripted responses left")
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def _ok_response(content: str = "hello", *, prompt_tokens: int = 10, completion_tokens: int = 5) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "id": "chatcmpl-test",
            "choices": [{"message": {"role": "assistant", "content": content}}],
            "usage": {
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": prompt_tokens + completion_tokens,
            },
        },
    )


def _provider(**kwargs):
    from app.llm.deepseek_client import DeepSeekLLMProvider

    return DeepSeekLLMProvider(**kwargs)


def _make_provider(
    *,
    redis: FakeRedis | None = None,
    transport: ScriptedTransport | None = None,
    audit: FakeAudit | None = None,
    chat_limit: int = 50,
    suggestion_limit: int = 20,
    now: Callable[[], datetime] | None = None,
    api_key: str = "sk-test",
    base_url: str = "https://api.deepseek.com",
    ledger=None,
    usage_sink=None,
    result_store=None,
    sleep: Callable[[float], None] | None = None,
    resolve_host: Callable[[str], list[str]] | None = None,
    egress_ip_allowlist: frozenset[str] | None = None,
):
    from app.llm.usage_limits import InMemoryReservationLedger, InMemoryUsageSink, InMemoryResultStore

    audit = audit or FakeAudit()
    transport = transport or ScriptedTransport(responses=[_ok_response()])
    client = httpx.Client(transport=transport, timeout=httpx.Timeout(10.0, read=60.0))
    return _provider(
        api_key=api_key,
        base_url=base_url,
        chat_daily_limit=chat_limit,
        suggestion_daily_limit=suggestion_limit,
        pricing_version="deepseek-chat-v1",
        redis_client=redis,
        http_client=client,
        audit=audit,
        clock=now or (lambda: datetime(2026, 12, 9, 12, 0, tzinfo=SHANGHAI)),
        ledger=ledger or InMemoryReservationLedger(),
        usage_sink=usage_sink or InMemoryUsageSink(),
        result_store=result_store or InMemoryResultStore(),
        sleep=sleep or (lambda _s: None),
        resolve_host=resolve_host or (lambda _h: ["1.2.3.4"]),
        egress_ip_allowlist=egress_ip_allowlist,
        concurrency_per_site=2,
        concurrency_global=8,
    )


# ---------------------------------------------------------------------------
# Unit / semantic tests (C1–C13, C15 + acceptance)
# ---------------------------------------------------------------------------


def test_c1_redis_unavailable_pg_still_admits_and_calls():
    from app.llm.usage_limits import llm_quota_key

    audit = FakeAudit()
    redis = FakeRedis(fail_ops={"incrby"})
    site_id = uuid.uuid4()
    logical_id = uuid.uuid4()
    p = _make_provider(redis=redis, audit=audit, transport=ScriptedTransport([_ok_response("ok")]))

    result = p.complete(
        site_id=site_id,
        purpose="chat",
        logical_request_id=logical_id,
        messages=[{"role": "user", "content": "hi"}],
    )

    assert result.content == "ok"
    row = p.ledger.get(site_id, "chat", logical_id)
    assert row is not None
    assert row.redis_synced is False
    assert row.state == "succeeded"
    assert audit.of("llm.redis_sync_failed")
    key = llm_quota_key(site_id, "chat", row.quota_bucket)
    assert key not in redis.data  # never successfully incr'd


def test_c2_retries_same_logical_id_occupy_once_with_multiple_usage_rows():
    site_id = uuid.uuid4()
    logical_id = uuid.uuid4()
    transport = ScriptedTransport(
        responses=[
            httpx.Response(429, json={"error": {"message": "rate"}}),
            httpx.Response(503, json={"error": {"message": "unavailable"}}),
            _ok_response("recovered"),
        ]
    )
    p = _make_provider(redis=FakeRedis(), transport=transport)

    result = p.complete(
        site_id=site_id,
        purpose="chat",
        logical_request_id=logical_id,
        messages=[{"role": "user", "content": "retry me"}],
    )

    assert result.content == "recovered"
    assert p.ledger.count_occupied(site_id, "chat", p.ledger.get(site_id, "chat", logical_id).quota_bucket) == 1
    events = p.usage_sink.list_for(logical_id)
    assert len(events) == 3
    assert [e.attempt_no for e in events] == [1, 2, 3]
    assert events[0].status == "failed"
    assert events[1].status == "failed"
    assert events[2].status == "ok"
    assert len({e.provider_attempt_id for e in events}) == 3


def test_c3_unknown_then_success_keeps_unknown_usage_and_occupies_once():
    site_id = uuid.uuid4()
    logical_id = uuid.uuid4()
    transport = ScriptedTransport(
        responses=[
            httpx.ReadTimeout("timed out"),
            _ok_response("later"),
        ]
    )
    p = _make_provider(redis=FakeRedis(), transport=transport)

    result = p.complete(
        site_id=site_id,
        purpose="suggestion",
        logical_request_id=logical_id,
        messages=[{"role": "user", "content": "brief"}],
    )

    assert result.content == "later"
    events = p.usage_sink.list_for(logical_id)
    assert len(events) == 2
    assert events[0].status == "unknown"
    assert events[0].prompt_tokens is None
    assert events[1].status == "ok"
    assert p.ledger.count_occupied(site_id, "suggestion", p.ledger.get(site_id, "suggestion", logical_id).quota_bucket) == 1


def test_c4_quota_resets_on_shanghai_calendar_day_and_purpose_independent():
    site_id = uuid.uuid4()
    day1 = datetime(2026, 12, 9, 23, 30, tzinfo=SHANGHAI)
    day2 = datetime(2026, 12, 10, 0, 5, tzinfo=SHANGHAI)
    clock = {"now": day1}

    p = _make_provider(
        redis=FakeRedis(),
        chat_limit=1,
        suggestion_limit=1,
        now=lambda: clock["now"],
        transport=ScriptedTransport([_ok_response("a"), _ok_response("b"), _ok_response("c"), _ok_response("d")]),
    )

    p.complete(site_id=site_id, purpose="chat", logical_request_id=uuid.uuid4(), messages=[{"role": "user", "content": "1"}])
    with pytest.raises(Exception) as exc_chat:
        p.complete(site_id=site_id, purpose="chat", logical_request_id=uuid.uuid4(), messages=[{"role": "user", "content": "2"}])
    assert getattr(exc_chat.value, "error_code", None) == "llm_quota_exceeded"

    # suggestion bucket independent
    p.complete(site_id=site_id, purpose="suggestion", logical_request_id=uuid.uuid4(), messages=[{"role": "user", "content": "s"}])

    clock["now"] = day2
    p.complete(site_id=site_id, purpose="chat", logical_request_id=uuid.uuid4(), messages=[{"role": "user", "content": "next day"}])


def test_c5_rebuild_redis_from_occupied_not_usage_events():
    from app.llm.usage_limits import llm_quota_key

    site_id = uuid.uuid4()
    redis = FakeRedis()
    p = _make_provider(redis=redis, chat_limit=10, transport=ScriptedTransport([_ok_response(), _ok_response()]))

    id1, id2 = uuid.uuid4(), uuid.uuid4()
    p.complete(site_id=site_id, purpose="chat", logical_request_id=id1, messages=[{"role": "user", "content": "a"}])
    p.complete(site_id=site_id, purpose="chat", logical_request_id=id2, messages=[{"role": "user", "content": "b"}])
    bucket = p.ledger.get(site_id, "chat", id1).quota_bucket
    key = llm_quota_key(site_id, "chat", bucket)

    # Drift Redis high; usage has 2 ok rows but OCCUPIED is authority
    redis.data[key] = 99
    rebuilt = p.rebuild_quota_cache(site_id=site_id, purpose="chat", quota_bucket=bucket)
    assert rebuilt == 2
    assert redis.data[key] == 2


def test_c6_same_logical_id_concurrent_reentry_occupies_once():
    site_id = uuid.uuid4()
    logical_id = uuid.uuid4()
    results: list[Any] = []
    errors: list[BaseException] = []

    # Hold winner inside HTTP so loser observes in-progress reservation
    entered_http = threading.Event()
    gate = threading.Event()

    def slow_handler(request: httpx.Request) -> httpx.Response:
        entered_http.set()
        gate.wait(timeout=5)
        return _ok_response("only-once")

    transport = httpx.MockTransport(slow_handler)
    client = httpx.Client(transport=transport)
    from app.llm.usage_limits import InMemoryReservationLedger, InMemoryUsageSink, InMemoryResultStore

    ledger = InMemoryReservationLedger()
    audit = FakeAudit()
    p = _provider(
        api_key="sk-test",
        base_url="https://api.deepseek.com",
        chat_daily_limit=50,
        suggestion_daily_limit=20,
        pricing_version="deepseek-chat-v1",
        redis_client=FakeRedis(),
        http_client=client,
        audit=audit,
        clock=lambda: datetime(2026, 12, 9, 12, 0, tzinfo=SHANGHAI),
        ledger=ledger,
        usage_sink=InMemoryUsageSink(),
        result_store=InMemoryResultStore(),
        sleep=lambda _s: None,
        resolve_host=lambda _h: ["1.2.3.4"],
        concurrency_per_site=2,
        concurrency_global=8,
    )

    def worker():
        try:
            results.append(
                p.complete(
                    site_id=site_id,
                    purpose="chat",
                    logical_request_id=logical_id,
                    messages=[{"role": "user", "content": "same"}],
                )
            )
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    t1 = threading.Thread(target=worker)
    t1.start()
    assert entered_http.wait(timeout=5)
    t2 = threading.Thread(target=worker)
    t2.start()
    t2.join(timeout=5)
    gate.set()
    t1.join(timeout=5)

    occupied = ledger.count_occupied(site_id, "chat", ledger.get(site_id, "chat", logical_id).quota_bucket)
    assert occupied == 1
    # Winner succeeds; loser sees in_progress — never double occupy
    assert len(results) == 1
    assert results[0].content == "only-once"
    assert len(errors) == 1
    assert getattr(errors[0], "error_code", None) == "llm_request_in_progress"


def test_c7_same_id_different_fingerprint_conflict():
    site_id = uuid.uuid4()
    logical_id = uuid.uuid4()
    p = _make_provider(
        redis=FakeRedis(),
        transport=ScriptedTransport([_ok_response("first"), _ok_response("second")]),
    )
    p.complete(
        site_id=site_id,
        purpose="chat",
        logical_request_id=logical_id,
        messages=[{"role": "user", "content": "A"}],
    )
    with pytest.raises(Exception) as exc:
        p.complete(
            site_id=site_id,
            purpose="chat",
            logical_request_id=logical_id,
            messages=[{"role": "user", "content": "B"}],
        )
    assert getattr(exc.value, "error_code", None) == "llm_request_conflict"
    assert getattr(exc.value, "http_status", None) == 409


def test_c8_refund_only_refundable_and_decr_only_when_redis_synced():
    from app.llm.usage_limits import llm_quota_key

    site_id = uuid.uuid4()
    redis = FakeRedis()
    p = _make_provider(redis=redis, chat_limit=5)
    # Manually reserve without dispatch
    logical_synced = uuid.uuid4()
    logical_unsynced = uuid.uuid4()
    bucket = "20261209"
    p.ledger.insert_reserved(
        site_id=site_id,
        purpose="chat",
        logical_request_id=logical_synced,
        fingerprint="fp1",
        quota_bucket=bucket,
    )
    p.ledger.mark_redis_synced(site_id, "chat", logical_synced, True)
    key = llm_quota_key(site_id, "chat", bucket)
    redis.data[key] = 1

    p.ledger.insert_reserved(
        site_id=site_id,
        purpose="chat",
        logical_request_id=logical_unsynced,
        fingerprint="fp2",
        quota_bucket=bucket,
    )

    assert p.refund(site_id=site_id, purpose="chat", logical_request_id=logical_synced, reason="stale")
    assert redis.data[key] == 0
    row = p.ledger.get(site_id, "chat", logical_synced)
    assert row.state == "failed"
    assert row.attempt_count == 0

    assert p.refund(site_id=site_id, purpose="chat", logical_request_id=logical_unsynced, reason="stale")
    assert redis.data[key] == 0  # no decr
    # Second refund is no-op (idempotent)
    assert p.refund(site_id=site_id, purpose="chat", logical_request_id=logical_synced, reason="again") is False


def test_c9_dispatched_never_refunds():
    site_id = uuid.uuid4()
    logical_id = uuid.uuid4()
    p = _make_provider(redis=FakeRedis())
    p.ledger.insert_reserved(
        site_id=site_id,
        purpose="chat",
        logical_request_id=logical_id,
        fingerprint="fp",
        quota_bucket="20261209",
    )
    p.ledger.mark_dispatched(site_id, "chat", logical_id)
    assert p.refund(site_id=site_id, purpose="chat", logical_request_id=logical_id, reason="crash") is False
    assert p.ledger.get(site_id, "chat", logical_id).state == "dispatched"


def test_c10_redis_key_loss_rebuild_while_pg_still_admits():
    from app.llm.usage_limits import llm_quota_key

    site_id = uuid.uuid4()
    redis = FakeRedis()
    p = _make_provider(
        redis=redis,
        chat_limit=2,
        transport=ScriptedTransport([_ok_response(), _ok_response()]),
    )
    id1 = uuid.uuid4()
    p.complete(site_id=site_id, purpose="chat", logical_request_id=id1, messages=[{"role": "user", "content": "a"}])
    bucket = p.ledger.get(site_id, "chat", id1).quota_bucket
    key = llm_quota_key(site_id, "chat", bucket)
    redis.delete(key)  # key loss
    # Still admits via PG
    p.complete(site_id=site_id, purpose="chat", logical_request_id=uuid.uuid4(), messages=[{"role": "user", "content": "b"}])
    rebuilt = p.rebuild_quota_cache(site_id=site_id, purpose="chat", quota_bucket=bucket)
    assert rebuilt == 2


def test_c11_result_persist_failure_leaves_unknown_no_reoccupy():
    site_id = uuid.uuid4()
    logical_id = uuid.uuid4()

    class BoomStore:
        def save(self, *args, **kwargs):
            raise RuntimeError("disk full")

        def load(self, *args, **kwargs):
            return None

    p = _make_provider(
        redis=FakeRedis(),
        transport=ScriptedTransport([_ok_response("x"), _ok_response("y")]),
        result_store=BoomStore(),
    )
    with pytest.raises(Exception) as exc:
        p.complete(
            site_id=site_id,
            purpose="chat",
            logical_request_id=logical_id,
            messages=[{"role": "user", "content": "persist"}],
        )
    # Terminal unknown; re-submit same id does not re-call provider
    row = p.ledger.get(site_id, "chat", logical_id)
    assert row.state == "unknown"
    assert getattr(exc.value, "error_code", None) in {"llm_result_persist_failed", "llm_unknown"}

    transport2 = ScriptedTransport([_ok_response("should-not-run")])
    p.http_client = httpx.Client(transport=transport2)
    again = p.complete(
        site_id=site_id,
        purpose="chat",
        logical_request_id=logical_id,
        messages=[{"role": "user", "content": "persist"}],
    )
    # Returns prior unknown semantics without new provider call
    assert again.status == "unknown"
    assert transport2.requests == []
    assert p.ledger.count_occupied(site_id, "chat", row.quota_bucket) == 1


def test_c12_terminal_resubmit_returns_cached_without_provider():
    site_id = uuid.uuid4()
    logical_id = uuid.uuid4()
    transport = ScriptedTransport([_ok_response("cached")])
    p = _make_provider(redis=FakeRedis(), transport=transport)
    first = p.complete(
        site_id=site_id,
        purpose="chat",
        logical_request_id=logical_id,
        messages=[{"role": "user", "content": "q"}],
    )
    assert first.content == "cached"
    second = p.complete(
        site_id=site_id,
        purpose="chat",
        logical_request_id=logical_id,
        messages=[{"role": "user", "content": "q"}],
    )
    assert second.content == "cached"
    assert len(transport.requests) == 1


def test_c13_uk_race_loser_never_touches_redis():
    site_id = uuid.uuid4()
    logical_id = uuid.uuid4()
    redis = FakeRedis()
    from app.llm.usage_limits import InMemoryReservationLedger, InMemoryUsageSink, InMemoryResultStore

    ledger = InMemoryReservationLedger()
    results: list[Any] = []
    errors: list[BaseException] = []

    def make_p():
        return _provider(
            api_key="sk-test",
            base_url="https://api.deepseek.com",
            chat_daily_limit=50,
            suggestion_daily_limit=20,
            pricing_version="deepseek-chat-v1",
            redis_client=redis,
            http_client=httpx.Client(transport=ScriptedTransport([_ok_response("w")])),
            audit=FakeAudit(),
            clock=lambda: datetime(2026, 12, 9, 12, 0, tzinfo=SHANGHAI),
            ledger=ledger,
            usage_sink=InMemoryUsageSink(),
            result_store=InMemoryResultStore(),
            sleep=lambda _s: None,
            resolve_host=lambda _h: ["1.2.3.4"],
            concurrency_per_site=8,
            concurrency_global=16,
        )

    def worker():
        try:
            results.append(
                make_p().complete(
                    site_id=site_id,
                    purpose="chat",
                    logical_request_id=logical_id,
                    messages=[{"role": "user", "content": "race"}],
                )
            )
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    t1 = threading.Thread(target=worker)
    t2 = threading.Thread(target=worker)
    t1.start()
    t2.start()
    t1.join(timeout=5)
    t2.join(timeout=5)

    row = ledger.get(site_id, "chat", logical_id)
    assert row is not None
    incr_ops = [op for op in redis.ops if op[0] == "incrby"]
    # Only winner may touch Redis; at most one successful incr for this key
    assert len(incr_ops) <= 1
    assert ledger.count_occupied(site_id, "chat", row.quota_bucket) == 1


def test_c15_redis_incr_timeout_continues_call_redis_synced_false():
    audit = FakeAudit()
    redis = FakeRedis(fail_ops={"incrby"})
    site_id = uuid.uuid4()
    logical_id = uuid.uuid4()
    p = _make_provider(redis=redis, audit=audit, transport=ScriptedTransport([_ok_response("go")]))

    result = p.complete(
        site_id=site_id,
        purpose="chat",
        logical_request_id=logical_id,
        messages=[{"role": "user", "content": "x"}],
    )
    assert result.content == "go"
    assert p.ledger.get(site_id, "chat", logical_id).redis_synced is False
    assert audit.of("llm.redis_sync_failed")
    # Must not blindly decr on refund of non-synced reserved row
    lid2 = uuid.uuid4()
    p.ledger.insert_reserved(site_id, "chat", lid2, "fp", "20261209")
    p.refund(site_id=site_id, purpose="chat", logical_request_id=lid2, reason="cleanup")
    assert not any(op[0] == "decrby" for op in redis.ops)


def test_quota_allows_count_equal_limit_not_ge():
    """Allow condition is COUNT(OCCUPIED) <= limit (boundary: 49→50 ok, 50→reject)."""
    site_id = uuid.uuid4()
    p = _make_provider(
        redis=FakeRedis(),
        chat_limit=2,
        transport=ScriptedTransport([_ok_response(), _ok_response(), _ok_response()]),
    )
    p.complete(site_id=site_id, purpose="chat", logical_request_id=uuid.uuid4(), messages=[{"role": "user", "content": "1"}])
    p.complete(site_id=site_id, purpose="chat", logical_request_id=uuid.uuid4(), messages=[{"role": "user", "content": "2"}])
    with pytest.raises(Exception) as exc:
        p.complete(site_id=site_id, purpose="chat", logical_request_id=uuid.uuid4(), messages=[{"role": "user", "content": "3"}])
    assert getattr(exc.value, "error_code", None) == "llm_quota_exceeded"
    rejected = [r for r in p.ledger.all_rows() if r.state == "failed" and r.attempt_count == 0]
    assert rejected
    assert all(r.redis_synced is False for r in rejected)


def test_wrong_key_or_network_fail_no_dirty_usage_and_terminal():
    site_id = uuid.uuid4()
    # 401: no retry; one clean failed usage row
    p = _make_provider(
        redis=FakeRedis(),
        transport=ScriptedTransport([httpx.Response(401, json={"error": {"message": "bad key"}})]),
    )
    logical_id = uuid.uuid4()
    with pytest.raises(Exception):
        p.complete(
            site_id=site_id,
            purpose="chat",
            logical_request_id=logical_id,
            messages=[{"role": "user", "content": "x"}],
        )
    events = p.usage_sink.list_for(logical_id)
    assert len(events) == 1
    assert events[0].status == "failed"
    assert events[0].prompt_tokens == 0 or events[0].prompt_tokens is None
    row = p.ledger.get(site_id, "chat", logical_id)
    assert row.state == "failed"
    assert row.attempt_count == 1

    # Connect error exhausted retries → unknown/failed rows well-formed
    p2 = _make_provider(
        redis=FakeRedis(),
        transport=ScriptedTransport(
            [
                httpx.ConnectError("offline"),
                httpx.ConnectError("offline"),
                httpx.ConnectError("offline"),
            ]
        ),
    )
    lid2 = uuid.uuid4()
    with pytest.raises(Exception):
        p2.complete(
            site_id=site_id,
            purpose="chat",
            logical_request_id=lid2,
            messages=[{"role": "user", "content": "y"}],
        )
    events2 = p2.usage_sink.list_for(lid2)
    assert len(events2) == 3
    assert all(e.status in {"failed", "unknown"} for e in events2)
    assert all(e.provider_attempt_id for e in events2)


def test_egress_blocked_forbidden_payload():
    audit = FakeAudit()
    p = _make_provider(redis=FakeRedis(), audit=audit, transport=ScriptedTransport([_ok_response()]))
    with pytest.raises(Exception) as exc:
        p.complete(
            site_id=uuid.uuid4(),
            purpose="chat",
            logical_request_id=uuid.uuid4(),
            messages=[{"role": "user", "content": "here is evidence_snapshot_json={...} dump"}],
        )
    assert getattr(exc.value, "error_code", None) == "llm_egress_blocked"
    assert audit.of("llm.egress_blocked")


def test_egress_base_url_non_allowlist_blocked():
    audit = FakeAudit()
    p = _make_provider(
        redis=FakeRedis(),
        audit=audit,
        base_url="https://evil.example.com",
        transport=ScriptedTransport([_ok_response()]),
    )
    with pytest.raises(Exception) as exc:
        p.complete(
            site_id=uuid.uuid4(),
            purpose="chat",
            logical_request_id=uuid.uuid4(),
            messages=[{"role": "user", "content": "hi"}],
        )
    assert getattr(exc.value, "error_code", None) == "llm_egress_blocked"


def test_egress_fake_ip_blocked_without_allowlist():
    audit = FakeAudit()
    p = _make_provider(
        redis=FakeRedis(),
        audit=audit,
        resolve_host=lambda _h: ["198.18.0.72"],
        transport=ScriptedTransport([_ok_response("ok")]),
    )
    with pytest.raises(Exception) as exc:
        p.complete(
            site_id=uuid.uuid4(),
            purpose="chat",
            logical_request_id=uuid.uuid4(),
            messages=[{"role": "user", "content": "hi"}],
        )
    assert getattr(exc.value, "error_code", None) == "llm_egress_blocked"
    assert audit.of("llm.egress_blocked")


def test_egress_fake_ip_allowed_with_cidr_allowlist():
    p = _make_provider(
        redis=FakeRedis(),
        resolve_host=lambda _h: ["198.18.0.72"],
        egress_ip_allowlist=frozenset({"198.18.0.0/16"}),
        transport=ScriptedTransport([_ok_response("ok-via-proxy")]),
    )
    result = p.complete(
        site_id=uuid.uuid4(),
        purpose="chat",
        logical_request_id=uuid.uuid4(),
        messages=[{"role": "user", "content": "hi"}],
    )
    assert result.status == "ok"
    assert result.content == "ok-via-proxy"


def test_config_exposes_deepseek_and_quota_settings():
    from app.config import Settings

    s = Settings(
        deepseek_api_key="sk-x",
        deepseek_base_url="https://api.deepseek.com",
        llm_quota_chat_daily=50,
        llm_quota_suggestion_daily=20,
        llm_pricing_version="deepseek-chat-v1",
    )
    assert s.deepseek_api_key == "sk-x"
    assert s.llm_quota_chat_daily == 50
    assert s.llm_quota_suggestion_daily == 20


def test_quota_key_single_constructor_uses_bucket_not_today():
    from app.llm.usage_limits import llm_quota_key

    site = uuid.uuid4()
    key = llm_quota_key(site, "chat", "20260101")
    assert key == f"llm_quota:{site}:chat:20260101"
    # Must not recompute from "today"
    assert "20261209" not in key


def test_fingerprint_stable():
    from app.llm.usage_limits import message_fingerprint

    msgs = [{"role": "user", "content": "你好"}]
    a = message_fingerprint("chat", msgs)
    b = message_fingerprint("chat", msgs)
    assert a == b
    assert a != message_fingerprint("suggestion", msgs)


# ---------------------------------------------------------------------------
# C14 — real Postgres concurrency (skip if unavailable)
# ---------------------------------------------------------------------------


_LLM_RESERVATIONS_DDL = """
CREATE TABLE IF NOT EXISTS llm_reservations (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  site_id uuid NOT NULL,
  purpose text NOT NULL CHECK (purpose IN ('chat', 'suggestion')),
  logical_request_id uuid NOT NULL,
  fingerprint text NOT NULL,
  quota_bucket text NOT NULL,
  state text NOT NULL DEFAULT 'reserved'
    CHECK (state IN ('reserved', 'dispatched', 'succeeded', 'failed', 'unknown')),
  attempt_count int NOT NULL DEFAULT 0,
  result_ref text,
  error_code text,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  terminal_at timestamptz,
  redis_synced boolean NOT NULL DEFAULT false,
  UNIQUE (site_id, purpose, logical_request_id)
);
"""


@requires_postgres
def test_c14_pg_advisory_lock_last_slot_race():
    from app.llm.usage_limits import PostgresReservationLedger, OCCUPIED_SQL_PREDICATE

    engine = create_engine(DATABASE_URL, pool_pre_ping=True, pool_size=8)
    site_id = uuid.uuid4()
    bucket = "20261209"
    limit = 50

    with engine.begin() as conn:
        conn.execute(text('CREATE EXTENSION IF NOT EXISTS "pgcrypto"'))
        conn.execute(text("DROP TABLE IF EXISTS llm_reservations"))
        conn.execute(text(_LLM_RESERVATIONS_DDL))
        # Seed 49 OCCUPIED succeeded rows
        for _ in range(49):
            conn.execute(
                text(
                    """
                    INSERT INTO llm_reservations
                      (site_id, purpose, logical_request_id, fingerprint, quota_bucket, state, attempt_count, redis_synced)
                    VALUES
                      (:site_id, 'chat', :lid, 'seed', :bucket, 'succeeded', 1, false)
                    """
                ),
                {"site_id": site_id, "lid": uuid.uuid4(), "bucket": bucket},
            )

    ledger = PostgresReservationLedger(engine)

    # Isolation assertion on a dedicated connection
    with engine.connect() as conn:
        conn = conn.execution_options(isolation_level="READ COMMITTED")
        with conn.begin():
            iso = conn.execute(text("SHOW transaction_isolation")).scalar()
            assert iso == "read committed"

    # Boundary: 49 occupied → one new must succeed
    ok_id = uuid.uuid4()
    admitted = ledger.reserve_and_admit(
        site_id=site_id,
        purpose="chat",
        logical_request_id=ok_id,
        fingerprint="fp-ok",
        quota_bucket=bucket,
        limit=limit,
    )
    assert admitted.admitted is True

    # Reset to 49: mark the 50th as failed attempt_count=0 (not OCCUPIED)
    with engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE llm_reservations SET state='failed', attempt_count=0 WHERE logical_request_id=:lid"
            ),
            {"lid": ok_id},
        )

    # Two concurrent new IDs → exactly one success
    outcomes: list[bool] = []
    barrier = threading.Barrier(2)

    def race():
        barrier.wait(timeout=10)
        local = PostgresReservationLedger(engine)
        res = local.reserve_and_admit(
            site_id=site_id,
            purpose="chat",
            logical_request_id=uuid.uuid4(),
            fingerprint=f"fp-{uuid.uuid4()}",
            quota_bucket=bucket,
            limit=limit,
        )
        outcomes.append(res.admitted)

    t1 = threading.Thread(target=race)
    t2 = threading.Thread(target=race)
    t1.start()
    t2.start()
    t1.join(timeout=15)
    t2.join(timeout=15)
    assert outcomes.count(True) == 1
    assert outcomes.count(False) == 1

    with engine.connect() as conn:
        occupied = conn.execute(
            text(
                f"""
                SELECT COUNT(*) FROM llm_reservations
                WHERE site_id=:site_id AND purpose='chat' AND quota_bucket=:bucket
                  AND ({OCCUPIED_SQL_PREDICATE})
                """
            ),
            {"site_id": site_id, "bucket": bucket},
        ).scalar()
        rejected = conn.execute(
            text(
                """
                SELECT COUNT(*) FROM llm_reservations
                WHERE site_id=:site_id AND purpose='chat' AND quota_bucket=:bucket
                  AND state='failed' AND attempt_count=0 AND redis_synced=false
                """
            ),
            {"site_id": site_id, "bucket": bucket},
        ).scalar()
    assert occupied == 50
    assert rejected >= 1

    # Already at 50 → must reject
    denied = ledger.reserve_and_admit(
        site_id=site_id,
        purpose="chat",
        logical_request_id=uuid.uuid4(),
        fingerprint="fp-deny",
        quota_bucket=bucket,
        limit=limit,
    )
    assert denied.admitted is False
    assert denied.row.state == "failed"
    assert denied.row.attempt_count == 0
    assert denied.row.redis_synced is False

    engine.dispose()
