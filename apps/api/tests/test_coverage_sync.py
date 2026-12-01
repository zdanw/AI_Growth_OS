"""Task 9: sync lock, coverage atomic batch, rankable day, missing definition ≠ 0."""

from __future__ import annotations

import os
import uuid
from datetime import date

import pytest
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import Session, sessionmaker

from tests.postgres_support import DATABASE_URL, POSTGRES_SKIP_REASON, postgres_available

requires_postgres = pytest.mark.skipif(
    not postgres_available(),
    reason=POSTGRES_SKIP_REASON,
)

DAY = date(2026, 11, 15)


@pytest.fixture(scope="module")
def coverage_db_engine():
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
def db(coverage_db_engine) -> Session:
    from app.config import get_settings
    from app.db import reset_db_state
    from app.models import Site

    get_settings.cache_clear()
    reset_db_state()

    factory = sessionmaker(bind=coverage_db_engine, autoflush=False, autocommit=False)
    session = factory()
    session.begin()
    site = Site(
        id=uuid.uuid4(),
        name="Coverage Site",
        domain=f"cov-{uuid.uuid4().hex[:8]}.com",
        timezone="UTC",
        currency="USD",
        allowed_hosts=["www.example.com", "example.com"],
    )
    session.add(site)
    session.flush()
    session.info["site"] = site
    try:
        yield session
    finally:
        session.rollback()
        session.close()
        reset_db_state()
        get_settings.cache_clear()


def _seed_binding(db: Session, site_id: uuid.UUID):
    from app.models import SiteGoogleBinding

    binding = SiteGoogleBinding(
        id=uuid.uuid4(),
        site_id=site_id,
        ga4_property_id="properties/999",
        ga4_property_currency="USD",
        ga4_property_timezone="UTC",
        binding_version=1,
    )
    db.add(binding)
    db.flush()
    return binding


def _ensure_value_head(
    db: Session,
    *,
    site_id: uuid.UUID,
    channel: str = "organic",
    window_days: int = 28,
    is_stale: bool = False,
):
    from app.models import SiteValueHead

    head = SiteValueHead(
        site_id=site_id,
        channel=channel,
        window_days=window_days,
        is_stale=is_stale,
        stale_reason=None,
        expected_definition_revisions={},
        expected_input_manifest={},
        expected_input_fingerprint="seed",
    )
    db.add(head)
    db.flush()
    return head


# --- Pure helpers (no DB) ---


def test_fingerprint_is_stable_for_equivalent_payloads():
    from app.services.coverage import content_fingerprint

    a = content_fingerprint(
        {
            "upserts": [{"url": "/b"}, {"url": "/a"}],
            "deletes": ["/z"],
            "shards_complete": ["p2", "p1"],
        }
    )
    b = content_fingerprint(
        {
            "shards_complete": ["p1", "p2"],
            "deletes": ["/z"],
            "upserts": [{"url": "/a"}, {"url": "/b"}],
        }
    )
    assert a == b
    assert len(a) == 64


def test_missing_definition_status_is_not_known_zero_without_row():
    """Absence of ga4_definition_date_status must not be treated as known zero."""
    from app.services.coverage import known_zero_allowed

    class _EmptySession:
        def scalar(self, _stmt):
            return None

    assert (
        known_zero_allowed(
            _EmptySession(),  # type: ignore[arg-type]
            site_id=uuid.uuid4(),
            day=DAY,
            conversion_definition_id=uuid.uuid4(),
            config_version=1,
        )
        is False
    )


# --- Sync lock ---


@requires_postgres
def test_sync_lock_rejects_second_active_job(db: Session):
    from app.services.sync_lock import SyncLockConflict, acquire_sync_lock

    site = db.info["site"]
    job = acquire_sync_lock(db, site_id=site.id, source="gsc")
    assert job.status == "pending"
    db.flush()

    with pytest.raises(SyncLockConflict):
        acquire_sync_lock(db, site_id=site.id, source="gsc")


@requires_postgres
def test_sync_lock_release_allows_new_acquire(db: Session):
    from app.services.sync_lock import (
        acquire_sync_lock,
        mark_sync_running,
        release_sync_lock,
    )

    site = db.info["site"]
    batch = uuid.uuid4()
    job = acquire_sync_lock(db, site_id=site.id, source="ga4")
    mark_sync_running(db, job, sync_batch_id=batch)
    assert job.status == "running"
    assert job.sync_batch_id == batch
    release_sync_lock(db, job, status="complete")
    assert job.status == "complete"
    assert job.completed_at is not None

    next_job = acquire_sync_lock(db, site_id=site.id, source="ga4")
    assert next_job.id != job.id
    assert next_job.status == "pending"


@requires_postgres
def test_expired_sync_lock_can_be_reacquired(db: Session):
    """Crashed pending/running locks expire via updated_at heartbeat TTL."""
    from datetime import datetime, timedelta, timezone

    from app.services.sync_lock import (
        DEFAULT_SYNC_LOCK_LEASE,
        SyncLockConflict,
        acquire_sync_lock,
        mark_sync_running,
    )

    site = db.info["site"]
    assert DEFAULT_SYNC_LOCK_LEASE >= timedelta(minutes=15)
    assert DEFAULT_SYNC_LOCK_LEASE <= timedelta(minutes=60)

    job = acquire_sync_lock(db, site_id=site.id, source="gsc")
    mark_sync_running(db, job, sync_batch_id=uuid.uuid4())
    # Still within lease → conflict
    with pytest.raises(SyncLockConflict):
        acquire_sync_lock(db, site_id=site.id, source="gsc", lease=timedelta(minutes=30))

    # Simulate crashed worker: heartbeat far in the past
    job.updated_at = datetime.now(timezone.utc) - timedelta(hours=2)
    db.flush()

    next_job = acquire_sync_lock(
        db, site_id=site.id, source="gsc", lease=timedelta(minutes=30)
    )
    assert next_job.id != job.id
    assert next_job.status == "pending"
    db.refresh(job)
    assert job.status == "failed"
    assert job.error is not None and "lease expired" in job.error


# --- Coverage + rankable ---


@requires_postgres
def test_page_complete_query_partial_still_rankable(db: Session):
    from app.services.coverage import (
        DATASET_GA4_LANDING_EVENT,
        DATASET_GSC_PAGE,
        DATASET_GSC_QUERY,
        is_rankable_day,
        rankable_day_statuses,
        record_coverage,
    )

    site = db.info["site"]
    binding = _seed_binding(db, site.id)
    batch = uuid.uuid4()

    record_coverage(
        db,
        site_id=site.id,
        source="gsc",
        dataset=DATASET_GSC_PAGE,
        day=DAY,
        status="complete",
        sync_batch_id=batch,
        batch_fingerprint="fp-page",
    )
    record_coverage(
        db,
        site_id=site.id,
        source="gsc",
        dataset=DATASET_GSC_QUERY,
        day=DAY,
        status="partial",
        sync_batch_id=batch,
        batch_fingerprint="fp-query",
        reason="shard_failed",
    )
    record_coverage(
        db,
        site_id=site.id,
        source="ga4",
        dataset=DATASET_GA4_LANDING_EVENT,
        day=DAY,
        status="complete",
        sync_batch_id=batch,
        batch_fingerprint="fp-ga4",
        ga4_binding_id=binding.id,
        ga4_binding_version=binding.binding_version,
    )
    db.flush()

    assert is_rankable_day(db, site_id=site.id, day=DAY) is True
    statuses = rankable_day_statuses(db, site_id=site.id, days=[DAY])
    assert statuses[DAY] is True


@requires_postgres
def test_rankable_requires_both_gsc_page_and_ga4_landing(db: Session):
    from app.services.coverage import (
        DATASET_GSC_PAGE,
        is_rankable_day,
        record_coverage,
    )

    site = db.info["site"]
    record_coverage(
        db,
        site_id=site.id,
        source="gsc",
        dataset=DATASET_GSC_PAGE,
        day=DAY,
        status="complete",
        sync_batch_id=uuid.uuid4(),
        batch_fingerprint="fp-page-only",
    )
    db.flush()
    # No GA4 binding / no ga4_landing_event coverage → not rankable
    assert is_rankable_day(db, site_id=site.id, day=DAY) is False


@requires_postgres
def test_missing_definition_and_conversion_not_treated_as_zero(db: Session):
    from app.services.coverage import (
        conversion_value_or_unknown,
        known_zero_allowed,
    )

    site = db.info["site"]
    def_id = uuid.uuid4()

    assert (
        known_zero_allowed(
            db,
            site_id=site.id,
            day=DAY,
            conversion_definition_id=def_id,
            config_version=1,
        )
        is False
    )
    # Missing conversion rows without definition_date_status must be unknown, not 0
    assert (
        conversion_value_or_unknown(
            db,
            site_id=site.id,
            day=DAY,
            conversion_definition_id=def_id,
            config_version=1,
        )
        is None
    )


@requires_postgres
def test_coverage_generation_increments_under_lock(db: Session):
    from app.models import SourceDateCoverage, SourceDateCoverageHistory
    from app.services.coverage import DATASET_GSC_PAGE, record_coverage

    site = db.info["site"]
    batch1 = uuid.uuid4()
    batch2 = uuid.uuid4()

    c1 = record_coverage(
        db,
        site_id=site.id,
        source="gsc",
        dataset=DATASET_GSC_PAGE,
        day=DAY,
        status="partial",
        sync_batch_id=batch1,
        batch_fingerprint="fp1",
    )
    db.flush()
    assert c1.coverage_generation == 1
    assert c1.current_history_id is not None
    first_history_id = c1.current_history_id

    c2 = record_coverage(
        db,
        site_id=site.id,
        source="gsc",
        dataset=DATASET_GSC_PAGE,
        day=DAY,
        status="complete",
        sync_batch_id=batch2,
        batch_fingerprint="fp2",
    )
    db.flush()
    assert c2.id == c1.id
    assert c2.coverage_generation == 2
    assert c2.status == "complete"
    assert c2.sync_batch_id == batch2

    hist_count = db.scalar(
        select(func.count())
        .select_from(SourceDateCoverageHistory)
        .where(
            SourceDateCoverageHistory.site_id == site.id,
            SourceDateCoverageHistory.dataset == DATASET_GSC_PAGE,
            SourceDateCoverageHistory.date == DAY,
        )
    )
    assert hist_count == 2
    assert c2.current_history_id != first_history_id

    pointer = db.scalar(
        select(SourceDateCoverage).where(SourceDateCoverage.id == c2.id)
    )
    assert pointer is not None
    assert pointer.current_history_id == c2.current_history_id


@requires_postgres
def test_enqueue_creates_stale_head_when_missing(db: Session):
    from app.models import SiteValueHead, ValueRecomputeQueue
    from app.services.value_recompute import mark_stale_and_enqueue

    site = db.info["site"]
    assert (
        db.get(SiteValueHead, (site.id, "organic", 28)) is None
    ), "precondition: no prior head"

    queue = mark_stale_and_enqueue(
        db,
        site_id=site.id,
        channel="organic",
        window_days=28,
        reason_codes=["sync_gsc"],
        trigger_refs=[{"sync_batch_id": str(uuid.uuid4())}],
        stale_reason="gsc_coverage_changed",
    )
    db.flush()

    head = db.get(SiteValueHead, (site.id, "organic", 28))
    assert head is not None
    assert head.is_stale is True
    assert head.stale_reason == "gsc_coverage_changed"
    assert head.expected_input_fingerprint.startswith("stale:")
    assert queue.status == "pending"
    assert (
        db.scalar(
            select(func.count())
            .select_from(ValueRecomputeQueue)
            .where(
                ValueRecomputeQueue.site_id == site.id,
                ValueRecomputeQueue.channel == "organic",
                ValueRecomputeQueue.window_days == 28,
            )
        )
        == 1
    )


@requires_postgres
def test_value_enqueue_merges_pending_and_does_not_mutate_leased(db: Session):
    from app.models import ValueRecomputeQueue
    from app.services.value_recompute import mark_stale_and_enqueue

    site = db.info["site"]
    _ensure_value_head(db, site_id=site.id, is_stale=False)

    q1 = mark_stale_and_enqueue(
        db,
        site_id=site.id,
        channel="organic",
        window_days=28,
        reason_codes=["sync_gsc"],
        trigger_refs=[{"sync_batch_id": str(uuid.uuid4())}],
        stale_reason="gsc_coverage_changed",
    )
    db.flush()
    assert q1.status == "pending"
    assert q1.payload_version == 1

    batch2 = uuid.uuid4()
    q2 = mark_stale_and_enqueue(
        db,
        site_id=site.id,
        channel="organic",
        window_days=28,
        reason_codes=["sync_ga4"],
        trigger_refs=[{"sync_batch_id": str(batch2)}],
        stale_reason="ga4_coverage_changed",
    )
    db.flush()
    assert q2.id == q1.id
    assert q2.payload_version == 2
    assert set(q2.reason_codes) == {"sync_gsc", "sync_ga4"}
    assert any(ref.get("sync_batch_id") == str(batch2) for ref in q2.trigger_refs)

    # Leased: do not mutate payload; create successor pending
    q2.status = "leased"
    q2.lease_token = "tok"
    q2.lease_owner = "worker-1"
    db.flush()

    q3 = mark_stale_and_enqueue(
        db,
        site_id=site.id,
        channel="organic",
        window_days=28,
        reason_codes=["sync_again"],
        trigger_refs=[{"sync_batch_id": str(uuid.uuid4())}],
        stale_reason="coverage_again",
    )
    db.flush()
    db.refresh(q2)
    assert q2.status == "superseded"
    assert q2.successor_queue_id == q3.id
    assert set(q2.reason_codes) == {"sync_gsc", "sync_ga4"}  # unchanged leased payload
    assert q3.status == "pending"
    assert "sync_again" in q3.reason_codes

    pending = db.scalars(
        select(ValueRecomputeQueue).where(
            ValueRecomputeQueue.site_id == site.id,
            ValueRecomputeQueue.status == "pending",
        )
    ).all()
    assert len(pending) == 1


@requires_postgres
def test_sync_batch_atomic_data_and_coverage(coverage_db_engine):
    """Source + coverage history/pointer + head stale + queue share one transaction."""
    from app.config import get_settings
    from app.db import reset_db_state
    from app.models import (
        GscPageDaily,
        Site,
        SiteValueHead,
        SourceDateCoverage,
        SourceDateCoverageHistory,
        ValueRecomputeQueue,
    )
    from app.services.coverage import DATASET_GSC_PAGE, record_coverage
    from app.services.value_recompute import mark_stale_and_enqueue

    get_settings.cache_clear()
    reset_db_state()
    factory = sessionmaker(bind=coverage_db_engine, autoflush=False, autocommit=False)

    # Seed committed site + fresh head
    site_id = uuid.uuid4()
    with factory() as seed:
        seed.add(
            Site(
                id=site_id,
                name="Atomic",
                domain=f"atomic-{uuid.uuid4().hex[:8]}.com",
                timezone="UTC",
                currency="USD",
                allowed_hosts=["example.com"],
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

    batch = uuid.uuid4()

    def _write_batch(session: Session, *, blow_up: bool) -> None:
        session.add(
            GscPageDaily(
                site_id=site_id,
                date=DAY,
                raw_url="https://example.com/",
                clicks=3,
                impressions=10,
                timezone_at_write="UTC",
                sync_batch_id=batch,
            )
        )
        record_coverage(
            session,
            site_id=site_id,
            source="gsc",
            dataset=DATASET_GSC_PAGE,
            day=DAY,
            status="complete",
            sync_batch_id=batch,
            batch_fingerprint="atomic-fp",
            quality_flags={"shards_complete": ["all"]},
        )
        mark_stale_and_enqueue(
            session,
            site_id=site_id,
            channel="organic",
            window_days=28,
            reason_codes=["sync_batch"],
            trigger_refs=[{"sync_batch_id": str(batch)}],
            stale_reason="gsc_sync",
        )
        session.flush()
        if blow_up:
            raise RuntimeError("simulated mid-batch failure")

    # Failure path: nothing partially visible
    with factory() as failing:
        with pytest.raises(RuntimeError, match="simulated"):
            with failing.begin():
                _write_batch(failing, blow_up=True)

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

    # Success path: source + history + pointer + stale + queue all committed together
    with factory() as ok:
        with ok.begin():
            _write_batch(ok, blow_up=False)

    with factory() as verify:
        pages = verify.scalars(select(GscPageDaily)).all()
        assert len(pages) == 1
        assert pages[0].sync_batch_id == batch

        pointer = verify.scalar(select(SourceDateCoverage))
        assert pointer is not None
        assert pointer.status == "complete"
        assert pointer.sync_batch_id == batch
        assert pointer.coverage_generation == 1
        assert pointer.current_history_id is not None

        history = verify.get(SourceDateCoverageHistory, pointer.current_history_id)
        assert history is not None
        assert history.sync_batch_id == batch
        assert history.coverage_generation == 1
        assert history.content_fingerprint == "atomic-fp"

        head = verify.get(SiteValueHead, (site_id, "organic", 28))
        assert head is not None
        assert head.is_stale is True
        assert head.stale_reason == "gsc_sync"

        queue = verify.scalars(select(ValueRecomputeQueue)).all()
        assert len(queue) == 1
        assert queue[0].status == "pending"
        assert queue[0].reason_codes == ["sync_batch"]
        assert any(
            ref.get("sync_batch_id") == str(batch) for ref in queue[0].trigger_refs
        )

    reset_db_state()
    get_settings.cache_clear()


@requires_postgres
def test_partial_status_forbidden_as_complete_via_record(db: Session):
    """Caller must pass explicit status; helper rejects inventing complete."""
    from app.services.coverage import DATASET_GSC_PAGE, CoverageError, record_coverage

    site = db.info["site"]
    with pytest.raises(CoverageError):
        record_coverage(
            db,
            site_id=site.id,
            source="gsc",
            dataset=DATASET_GSC_PAGE,
            day=DAY,
            status="complete",
            sync_batch_id=uuid.uuid4(),
            batch_fingerprint="x",
            quality_flags={"shards_failed": ["p3"]},
        )
