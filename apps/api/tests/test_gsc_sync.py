"""Task 10: GSC sync — per-dataset coverage, idempotent upsert, no hole-fill."""

from __future__ import annotations

import json
import os
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any
from urllib.parse import unquote

import httpx
import pytest
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import Session, sessionmaker

from tests.postgres_support import DATABASE_URL, POSTGRES_SKIP_REASON, postgres_available

requires_postgres = pytest.mark.skipif(
    not postgres_available(),
    reason=POSTGRES_SKIP_REASON,
)

DAY = date(2026, 11, 15)
ENCRYPT_KEY = "a" * 64
GSC_SITE_URL = "https://www.example.com/"
ACCESS_TOKEN = "test-access-token"
REFRESH_TOKEN = "test-refresh-token"


@pytest.fixture(scope="module")
def gsc_db_engine():
    from alembic import command
    from alembic.config import Config

    from app.config import get_settings

    os.environ["DATABASE_URL"] = DATABASE_URL
    get_settings.cache_clear()

    eng = create_engine(DATABASE_URL, pool_pre_ping=True)
    with eng.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS citext"))
        conn.execute(text('CREATE EXTENSION IF NOT EXISTS "pgcrypto"'))

    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", DATABASE_URL)
    command.upgrade(cfg, "head")
    yield eng
    eng.dispose()


@pytest.fixture
def db(gsc_db_engine) -> Session:
    from app.config import get_settings
    from app.db import reset_db_state
    from app.models import GoogleCredential, Site, SiteGoogleBinding
    from app.security.token_crypto import encrypt_secret

    get_settings.cache_clear()
    reset_db_state()
    os.environ["CREDENTIAL_ENCRYPT_KEY"] = ENCRYPT_KEY

    factory = sessionmaker(bind=gsc_db_engine, autoflush=False, autocommit=False)
    session = factory()
    session.begin()
    site = Site(
        id=uuid.uuid4(),
        name="GSC Site",
        domain=f"gsc-{uuid.uuid4().hex[:8]}.com",
        timezone="America/New_York",
        currency="USD",
        allowed_hosts=["www.example.com", "example.com"],
    )
    session.add(site)
    session.flush()
    session.add(
        SiteGoogleBinding(
            id=uuid.uuid4(),
            site_id=site.id,
            gsc_site_url=GSC_SITE_URL,
            binding_version=1,
        )
    )
    session.add(
        GoogleCredential(
            site_id=site.id,
            encrypted_refresh_token=encrypt_secret(REFRESH_TOKEN, ENCRYPT_KEY),
            encrypted_access_token=encrypt_secret(ACCESS_TOKEN, ENCRYPT_KEY),
            token_expiry=datetime.now(timezone.utc) + timedelta(hours=1),
            scopes=[
                "https://www.googleapis.com/auth/webmasters.readonly",
            ],
        )
    )
    session.flush()
    session.info["site"] = site
    try:
        yield session
    finally:
        session.rollback()
        session.close()
        reset_db_state()
        get_settings.cache_clear()


def _parse_query_body(request: httpx.Request) -> dict[str, Any]:
    return json.loads(request.content.decode("utf-8"))


def _gsc_rows_response(rows: list[dict[str, Any]]) -> httpx.Response:
    return httpx.Response(200, json={"rows": rows})


def _make_transport(
    *,
    page_pages: list[list[dict[str, Any]]],
    query_pages: list[list[dict[str, Any]]] | None = None,
    query_page_pages: list[list[dict[str, Any]]] | None = None,
    query_fail_after_pages: int | None = None,
    status_sequence: list[httpx.Response] | None = None,
) -> tuple[httpx.MockTransport, dict[str, Any]]:
    """Build MockTransport keyed by Search Analytics dimensions."""
    state: dict[str, Any] = {
        "calls": [],
        "page_idx": 0,
        "query_idx": 0,
        "query_page_idx": 0,
        "status_idx": 0,
    }
    query_pages = query_pages if query_pages is not None else [[]]
    query_page_pages = query_page_pages if query_page_pages is not None else [[]]

    def handler(request: httpx.Request) -> httpx.Response:
        state["calls"].append(
            {
                "method": request.method,
                "url": str(request.url),
                "body": request.content.decode("utf-8") if request.content else "",
            }
        )
        if status_sequence is not None and state["status_idx"] < len(status_sequence):
            resp = status_sequence[state["status_idx"]]
            state["status_idx"] += 1
            if resp.status_code >= 400:
                return resp

        if "oauth2.googleapis.com/token" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "access_token": ACCESS_TOKEN,
                    "expires_in": 3600,
                    "token_type": "Bearer",
                },
            )

        assert "searchAnalytics/query" in str(request.url)
        assert request.headers.get("Authorization") == f"Bearer {ACCESS_TOKEN}"
        # Ensure site URL path decoding matches binding
        assert unquote(str(request.url.path)).endswith(
            f"/sites/{GSC_SITE_URL}/searchAnalytics/query"
        ) or GSC_SITE_URL.rstrip("/") in unquote(str(request.url.path))

        body = _parse_query_body(request)
        dims = tuple(body.get("dimensions") or [])

        if dims == ("page",):
            idx = state["page_idx"]
            state["page_idx"] += 1
            page = page_pages[idx] if idx < len(page_pages) else []
            return _gsc_rows_response(page)

        if dims == ("query",):
            idx = state["query_idx"]
            if query_fail_after_pages is not None and idx >= query_fail_after_pages:
                return httpx.Response(500, json={"error": "boom"})
            state["query_idx"] += 1
            page = query_pages[idx] if idx < len(query_pages) else []
            return _gsc_rows_response(page)

        if dims == ("query", "page"):
            idx = state["query_page_idx"]
            state["query_page_idx"] += 1
            page = query_page_pages[idx] if idx < len(query_page_pages) else []
            return _gsc_rows_response(page)

        raise AssertionError(f"Unexpected dimensions: {dims!r}")

    return httpx.MockTransport(handler), state


def _client(transport: httpx.MockTransport) -> httpx.Client:
    return httpx.Client(transport=transport)


def _run_sync(
    db: Session,
    *,
    client: httpx.Client,
    start: date = DAY,
    end: date = DAY,
    page_size: int = 25000,
    sleep_calls: list[float] | None = None,
    sync_batch_id: uuid.UUID | None = None,
):
    from app.services.google_gsc import sync_gsc_site

    def _sleep(seconds: float) -> None:
        if sleep_calls is not None:
            sleep_calls.append(seconds)

    return sync_gsc_site(
        db,
        site_id=db.info["site"].id,
        start_date=start,
        end_date=end,
        http_client=client,
        sleep=_sleep if sleep_calls is not None else (lambda _s: None),
        page_size=page_size,
        credential_encrypt_key=ENCRYPT_KEY,
        sync_batch_id=sync_batch_id,
    )


# --- Pure backoff (no DB) ---


def test_gsc_backoff_respects_retry_after_and_retries_5xx():
    from app.services.google_gsc import gsc_request_with_backoff

    sleeps: list[float] = []
    responses = [
        httpx.Response(429, headers={"Retry-After": "2"}, json={"error": "rate"}),
        httpx.Response(503, json={"error": "unavailable"}),
        httpx.Response(200, json={"rows": []}),
    ]
    idx = {"i": 0}

    class _FakeClient:
        def request(self, method, url, **kwargs):
            i = idx["i"]
            idx["i"] += 1
            return responses[i]

    resp = gsc_request_with_backoff(
        _FakeClient(),  # type: ignore[arg-type]
        "POST",
        "https://example.test/query",
        sleep=sleeps.append,
        json={"startDate": "2026-11-15"},
    )
    assert resp.status_code == 200
    assert sleeps[0] == 2.0
    assert sleeps[1] == 1.0  # exponential base after 503 without Retry-After


def test_token_refresh_requires_google_client_settings(monkeypatch):
    from app.config import get_settings
    from app.models import GoogleCredential
    from app.services.google_gsc import GscSyncError, _access_token

    # Empty strings override repo .env values (env vars win in pydantic-settings),
    # so this test is hermetic even on machines with real Google credentials.
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "")
    monkeypatch.setenv("CREDENTIAL_ENCRYPT_KEY", ENCRYPT_KEY)
    get_settings.cache_clear()

    from app.security.token_crypto import encrypt_secret

    cred = GoogleCredential(
        site_id=uuid.uuid4(),
        encrypted_refresh_token=encrypt_secret(REFRESH_TOKEN, ENCRYPT_KEY),
        encrypted_access_token=encrypt_secret(ACCESS_TOKEN, ENCRYPT_KEY),
        token_expiry=datetime.now(timezone.utc) - timedelta(hours=1),
        scopes=["https://www.googleapis.com/auth/webmasters.readonly"],
    )

    class _Db:
        def flush(self):
            return None

    with pytest.raises(GscSyncError, match="GOOGLE_CLIENT"):
        _access_token(
            _Db(),  # type: ignore[arg-type]
            cred,
            client=httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500))),
            sleep=lambda _s: None,
            encrypt_key=ENCRYPT_KEY,
        )
    get_settings.cache_clear()


# --- Integration ---


@requires_postgres
def test_gsc_sync_idempotent_upsert_updates_metrics(db: Session):
    from app.models import GscPageDaily

    page_row = {
        "keys": ["https://www.example.com/a"],
        "clicks": 3,
        "impressions": 30,
        "ctr": 0.1,
        "position": 4.5,
    }
    transport, _ = _make_transport(
        page_pages=[[page_row]],
        query_pages=[[]],
        query_page_pages=[[]],
    )
    with _client(transport) as client:
        _run_sync(db, client=client)
    db.flush()

    updated = {
        **page_row,
        "clicks": 9,
        "impressions": 90,
        "ctr": 0.1,
        "position": 3.2,
    }
    transport2, _ = _make_transport(
        page_pages=[[updated]],
        query_pages=[[]],
        query_page_pages=[[]],
    )
    with _client(transport2) as client:
        _run_sync(db, client=client)
    db.flush()

    rows = db.scalars(
        select(GscPageDaily).where(GscPageDaily.site_id == db.info["site"].id)
    ).all()
    assert len(rows) == 1
    assert rows[0].clicks == 9
    assert rows[0].impressions == 90
    assert rows[0].position == Decimal("3.2000") or float(rows[0].position) == 3.2
    assert rows[0].timezone_at_write == "America/New_York"


@requires_postgres
def test_gsc_page_complete_query_partial_independent_coverage(db: Session):
    from app.models import SourceDateCoverage
    from app.services.coverage import DATASET_GSC_PAGE, DATASET_GSC_QUERY

    page_size = 2
    page_row = {
        "keys": ["https://www.example.com/"],
        "clicks": 1,
        "impressions": 10,
        "ctr": 0.1,
        "position": 5.0,
    }
    # First query page full → implies more; next page hard-fails → partial
    q1 = [
        {
            "keys": [f"q{i}"],
            "clicks": 1,
            "impressions": 2,
            "ctr": 0.5,
            "position": 1.0,
        }
        for i in range(page_size)
    ]
    transport, _ = _make_transport(
        page_pages=[[page_row]],
        query_pages=[q1],
        query_fail_after_pages=1,
        query_page_pages=[[]],
    )
    with _client(transport) as client:
        _run_sync(db, client=client, page_size=page_size)
    db.flush()

    page_cov = db.scalar(
        select(SourceDateCoverage).where(
            SourceDateCoverage.site_id == db.info["site"].id,
            SourceDateCoverage.source == "gsc",
            SourceDateCoverage.dataset == DATASET_GSC_PAGE,
            SourceDateCoverage.date == DAY,
        )
    )
    query_cov = db.scalar(
        select(SourceDateCoverage).where(
            SourceDateCoverage.site_id == db.info["site"].id,
            SourceDateCoverage.source == "gsc",
            SourceDateCoverage.dataset == DATASET_GSC_QUERY,
            SourceDateCoverage.date == DAY,
        )
    )
    assert page_cov is not None and page_cov.status == "complete"
    assert query_cov is not None and query_cov.status == "partial"


@requires_postgres
def test_gsc_incomplete_pagination_must_not_be_complete(db: Session):
    from app.models import GscPageDaily, SourceDateCoverage
    from app.services.coverage import DATASET_GSC_PAGE

    page_size = 2
    full_page = [
        {
            "keys": [f"https://www.example.com/p{i}"],
            "clicks": 1,
            "impressions": 5,
            "ctr": 0.2,
            "position": 2.0,
        }
        for i in range(page_size)
    ]
    # Only deliver first page then 500s → cannot finish pagination
    transport, _ = _make_transport(
        page_pages=[full_page],
        query_pages=[[]],
        query_page_pages=[[]],
        status_sequence=[
            # First real analytics call succeeds via page_pages; force subsequent page fetches to 500
        ],
    )

    # Custom transport: page first call OK (full page_size), second call 500 forever
    state = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if "oauth2.googleapis.com/token" in str(request.url):
            return httpx.Response(200, json={"access_token": ACCESS_TOKEN, "expires_in": 3600})
        body = _parse_query_body(request)
        dims = tuple(body.get("dimensions") or [])
        if dims == ("page",):
            state["n"] += 1
            if state["n"] == 1:
                return _gsc_rows_response(full_page)
            return httpx.Response(500, json={"error": "page2"})
        # other datasets empty complete
        return _gsc_rows_response([])

    with _client(httpx.MockTransport(handler)) as client:
        _run_sync(db, client=client, page_size=page_size)
    db.flush()

    cov = db.scalar(
        select(SourceDateCoverage).where(
            SourceDateCoverage.dataset == DATASET_GSC_PAGE,
            SourceDateCoverage.date == DAY,
        )
    )
    assert cov is not None
    assert cov.status != "complete"
    assert cov.status in {"partial", "failed"}
    assert db.scalar(select(func.count()).select_from(GscPageDaily)) == page_size


@requires_postgres
def test_gsc_sync_transaction_rollback_leaves_no_orphans(gsc_db_engine):
    from app.config import get_settings
    from app.db import reset_db_state
    from app.models import (
        GoogleCredential,
        GscPageDaily,
        Site,
        SiteGoogleBinding,
        SiteValueHead,
        SourceDateCoverage,
        SourceDateCoverageHistory,
        ValueRecomputeQueue,
    )
    from app.security.token_crypto import encrypt_secret
    from app.services import google_gsc

    get_settings.cache_clear()
    reset_db_state()
    os.environ["CREDENTIAL_ENCRYPT_KEY"] = ENCRYPT_KEY
    factory = sessionmaker(bind=gsc_db_engine, autoflush=False, autocommit=False)

    site_id = uuid.uuid4()
    with factory() as seed:
        seed.add(
            Site(
                id=site_id,
                name="Rollback",
                domain=f"rb-{uuid.uuid4().hex[:8]}.com",
                timezone="UTC",
                currency="USD",
                allowed_hosts=["example.com"],
            )
        )
        seed.flush()
        seed.add(
            SiteGoogleBinding(
                site_id=site_id,
                gsc_site_url=GSC_SITE_URL,
                binding_version=1,
            )
        )
        seed.add(
            GoogleCredential(
                site_id=site_id,
                encrypted_refresh_token=encrypt_secret(REFRESH_TOKEN, ENCRYPT_KEY),
                encrypted_access_token=encrypt_secret(ACCESS_TOKEN, ENCRYPT_KEY),
                token_expiry=datetime.now(timezone.utc) + timedelta(hours=1),
                scopes=["https://www.googleapis.com/auth/webmasters.readonly"],
            )
        )
        seed.add(
            SiteValueHead(
                site_id=site_id,
                channel="organic",
                window_days=28,
                is_stale=False,
                stale_reason=None,
                expected_definition_revisions={},
                expected_input_manifest={},
                expected_input_fingerprint="seed",
            )
        )
        seed.commit()

    page_row = {
        "keys": ["https://www.example.com/"],
        "clicks": 2,
        "impressions": 20,
        "ctr": 0.1,
        "position": 4.0,
    }
    transport, _ = _make_transport(
        page_pages=[[page_row]],
        query_pages=[[]],
        query_page_pages=[[]],
    )

    real_record = google_gsc.record_coverage

    def boom(*args, **kwargs):
        # Fail after first dataset coverage write attempt
        if kwargs.get("dataset") == "gsc_query":
            raise RuntimeError("simulated mid-batch failure")
        return real_record(*args, **kwargs)

    with factory() as session:
        with pytest.raises(RuntimeError, match="simulated"):
            with session.begin():
                with _client(transport) as client:
                    # Patch at module used by sync
                    import app.services.google_gsc as mod

                    original = mod.record_coverage
                    mod.record_coverage = boom  # type: ignore[assignment]
                    try:
                        mod.sync_gsc_site(
                            session,
                            site_id=site_id,
                            start_date=DAY,
                            end_date=DAY,
                            http_client=client,
                            sleep=lambda _s: None,
                            credential_encrypt_key=ENCRYPT_KEY,
                        )
                    finally:
                        mod.record_coverage = original

    with factory() as check:
        assert check.scalar(select(func.count()).select_from(GscPageDaily)) == 0
        assert check.scalar(select(func.count()).select_from(SourceDateCoverage)) == 0
        assert (
            check.scalar(select(func.count()).select_from(SourceDateCoverageHistory))
            == 0
        )
        assert check.scalar(select(func.count()).select_from(ValueRecomputeQueue)) == 0
        head = check.get(SiteValueHead, (site_id, "organic", 28))
        assert head is not None
        assert head.is_stale is False

    reset_db_state()
    get_settings.cache_clear()


@requires_postgres
def test_gsc_sync_success_enqueues_value_recompute(db: Session):
    from app.models import SiteValueHead, ValueRecomputeQueue

    transport, _ = _make_transport(
        page_pages=[
            [
                {
                    "keys": ["https://www.example.com/"],
                    "clicks": 5,
                    "impressions": 50,
                    "ctr": 0.1,
                    "position": 3.0,
                }
            ]
        ],
        query_pages=[[]],
        query_page_pages=[[]],
    )
    with _client(transport) as client:
        result = _run_sync(db, client=client)
    db.flush()

    head = db.get(SiteValueHead, (db.info["site"].id, "organic", 28))
    assert head is not None
    assert head.is_stale is True

    queue = db.scalars(
        select(ValueRecomputeQueue).where(
            ValueRecomputeQueue.site_id == db.info["site"].id
        )
    ).all()
    assert len(queue) == 1
    assert queue[0].status == "pending"
    assert "sync_gsc" in queue[0].reason_codes
    assert result["sync_batch_id"] is not None
    assert any(
        ref.get("sync_batch_id") == str(result["sync_batch_id"])
        for ref in queue[0].trigger_refs
    )


@requires_postgres
def test_gsc_sync_does_not_fill_missing_urls_with_zeros(db: Session):
    """API empty day → no fabricated zero-click rows."""
    from app.models import GscPageDaily

    transport, _ = _make_transport(
        page_pages=[[]],
        query_pages=[[]],
        query_page_pages=[[]],
    )
    with _client(transport) as client:
        _run_sync(db, client=client)
    db.flush()
    assert db.scalar(select(func.count()).select_from(GscPageDaily)) == 0


@requires_postgres
def test_gsc_complete_resync_deletes_ghost_rows(db: Session):
    """Second complete sync with fewer keys drops ghosts; coverage stays complete."""
    from app.models import GscPageDaily, SourceDateCoverage
    from app.services.coverage import DATASET_GSC_PAGE

    first = [
        {
            "keys": ["https://www.example.com/a"],
            "clicks": 1,
            "impressions": 10,
            "ctr": 0.1,
            "position": 2.0,
        },
        {
            "keys": ["https://www.example.com/b"],
            "clicks": 2,
            "impressions": 20,
            "ctr": 0.1,
            "position": 3.0,
        },
    ]
    transport1, _ = _make_transport(
        page_pages=[first],
        query_pages=[[]],
        query_page_pages=[[]],
    )
    with _client(transport1) as client:
        _run_sync(db, client=client)
    db.flush()
    assert (
        db.scalar(
            select(func.count())
            .select_from(GscPageDaily)
            .where(GscPageDaily.site_id == db.info["site"].id)
        )
        == 2
    )

    second = [
        {
            "keys": ["https://www.example.com/a"],
            "clicks": 9,
            "impressions": 90,
            "ctr": 0.1,
            "position": 1.5,
        }
    ]
    transport2, _ = _make_transport(
        page_pages=[second],
        query_pages=[[]],
        query_page_pages=[[]],
    )
    with _client(transport2) as client:
        _run_sync(db, client=client)
    db.flush()

    rows = db.scalars(
        select(GscPageDaily).where(GscPageDaily.site_id == db.info["site"].id)
    ).all()
    assert len(rows) == 1
    assert rows[0].raw_url == "https://www.example.com/a"
    assert rows[0].clicks == 9

    cov = db.scalar(
        select(SourceDateCoverage).where(
            SourceDateCoverage.site_id == db.info["site"].id,
            SourceDateCoverage.dataset == DATASET_GSC_PAGE,
            SourceDateCoverage.date == DAY,
        )
    )
    assert cov is not None
    assert cov.status == "complete"
    # Fingerprint must reflect deletes (content changed vs upsert-only)
    assert cov.content_fingerprint
    assert len(cov.content_fingerprint) == 64


@requires_postgres
def test_gsc_session_factory_fetches_outside_write_txn(gsc_db_engine, monkeypatch):
    """session_factory path: HTTP between prep commit and apply begin."""
    from app.config import get_settings
    from app.db import reset_db_state
    from app.models import GoogleCredential, GscPageDaily, Site, SiteGoogleBinding
    from app.security.token_crypto import encrypt_secret
    from app.services.google_gsc import sync_gsc_site

    get_settings.cache_clear()
    reset_db_state()
    monkeypatch.setenv("CREDENTIAL_ENCRYPT_KEY", ENCRYPT_KEY)
    get_settings.cache_clear()

    factory = sessionmaker(bind=gsc_db_engine, autoflush=False, autocommit=False)
    site_id = uuid.uuid4()
    with factory() as seed:
        seed.add(
            Site(
                id=site_id,
                name="Txn",
                domain=f"txn-{uuid.uuid4().hex[:8]}.com",
                timezone="UTC",
                currency="USD",
                allowed_hosts=["example.com"],
            )
        )
        seed.flush()
        seed.add(
            SiteGoogleBinding(
                site_id=site_id, gsc_site_url=GSC_SITE_URL, binding_version=1
            )
        )
        seed.add(
            GoogleCredential(
                site_id=site_id,
                encrypted_refresh_token=encrypt_secret(REFRESH_TOKEN, ENCRYPT_KEY),
                encrypted_access_token=encrypt_secret(ACCESS_TOKEN, ENCRYPT_KEY),
                token_expiry=datetime.now(timezone.utc) + timedelta(hours=1),
                scopes=["https://www.googleapis.com/auth/webmasters.readonly"],
            )
        )
        seed.commit()

    phase = {"http": False, "in_write": False}
    page_row = {
        "keys": ["https://www.example.com/"],
        "clicks": 1,
        "impressions": 1,
        "ctr": 1.0,
        "position": 1.0,
    }
    http_while_write = {"bad": False}

    def handler(request: httpx.Request) -> httpx.Response:
        if "searchAnalytics/query" in str(request.url):
            phase["http"] = True
            if phase["in_write"]:
                http_while_write["bad"] = True
            body = _parse_query_body(request)
            dims = tuple(body.get("dimensions") or [])
            if dims == ("page",):
                return _gsc_rows_response([page_row])
            return _gsc_rows_response([])
        return httpx.Response(404)

    import app.services.google_gsc as mod

    real_apply = mod.apply_gsc_slices

    def _apply(db, prep, slices, **kwargs):
        phase["in_write"] = True
        try:
            return real_apply(db, prep, slices, **kwargs)
        finally:
            phase["in_write"] = False

    monkeypatch.setattr(mod, "apply_gsc_slices", _apply)

    with _client(httpx.MockTransport(handler)) as client:
        result = sync_gsc_site(
            session_factory=factory,
            site_id=site_id,
            start_date=DAY,
            end_date=DAY,
            http_client=client,
            sleep=lambda _s: None,
            credential_encrypt_key=ENCRYPT_KEY,
        )

    assert phase["http"] is True
    assert http_while_write["bad"] is False
    assert result["sync_batch_id"] is not None

    with factory() as check:
        assert check.scalar(select(func.count()).select_from(GscPageDaily)) == 1

    reset_db_state()
    get_settings.cache_clear()
