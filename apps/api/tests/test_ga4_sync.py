"""Task 11: GA4 sync, capability gates, attribution, scope, outbox boundaries."""

from __future__ import annotations

import os
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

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
DAY2 = date(2026, 11, 16)
ENCRYPT_KEY = "b" * 64
ACCESS_TOKEN = "ga4-access-token"
REFRESH_TOKEN = "ga4-refresh-token"
PROPERTY_ID = "properties/123456"


@pytest.fixture(scope="module")
def ga4_db_engine():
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
def db(ga4_db_engine) -> Session:
    from app.config import get_settings
    from app.db import reset_db_state
    from app.models import GoogleCredential, Site, SiteGoogleBinding
    from app.security.token_crypto import encrypt_secret
    from app.services.site_config import save_site_config
    from app.services.url_identity import create_or_advance_identity_rules

    get_settings.cache_clear()
    reset_db_state()
    os.environ["CREDENTIAL_ENCRYPT_KEY"] = ENCRYPT_KEY

    factory = sessionmaker(bind=ga4_db_engine, autoflush=False, autocommit=False)
    session = factory()
    session.begin()
    site = Site(
        id=uuid.uuid4(),
        name="GA4 Site",
        domain=f"ga4-{uuid.uuid4().hex[:8]}.com",
        timezone="UTC",
        currency="USD",
        allowed_hosts=["www.example.com", "example.com"],
    )
    session.add(site)
    session.flush()
    rules = create_or_advance_identity_rules(
        session,
        site_id=site.id,
        rules={
            "preferred_host": "www.example.com",
            "strip_params": ["utm_source"],
            "trailing_slash": "strip",
        },
        algorithm_version="norm-v1",
    )
    binding = SiteGoogleBinding(
        id=uuid.uuid4(),
        site_id=site.id,
        ga4_property_id=PROPERTY_ID,
        ga4_property_currency="USD",
        ga4_property_timezone="UTC",
        binding_version=1,
    )
    session.add(binding)
    session.add(
        GoogleCredential(
            site_id=site.id,
            encrypted_refresh_token=encrypt_secret(REFRESH_TOKEN, ENCRYPT_KEY),
            encrypted_access_token=encrypt_secret(ACCESS_TOKEN, ENCRYPT_KEY),
            token_expiry=datetime.now(timezone.utc) + timedelta(hours=1),
            scopes=["https://www.googleapis.com/auth/analytics.readonly"],
        )
    )
    session.flush()
    event_def_id = uuid.uuid4()
    unique_def_id = uuid.uuid4()
    cfg = save_site_config(
        session,
        site_id=site.id,
        business_profile={"name": "GA4"},
        conversion_definitions=[
            {
                "id": str(event_def_id),
                "name": "lead",
                "event_name": "generate_lead",
                "counting_mode": "event_count",
                "value_source": "fixed",
                "fixed_value": 50,
                "value_currency": "USD",
                "necessary": True,
                "effective_from": "2026-11-01",
                "effective_to": None,
            },
            {
                "id": str(unique_def_id),
                "name": "purchase",
                "event_name": "purchase",
                "counting_mode": "unique_conversion_id",
                "dedupe_key_name": "transaction_id",
                "value_source": "event_value",
                "value_currency": "USD",
                "necessary": True,
                "effective_from": "2026-11-01",
                "effective_to": None,
            },
        ],
        money_pages=[],
        identity_rules_version=rules.version,
        ga4_binding_id=binding.id,
        ga4_binding_version=binding.binding_version,
    )
    session.info["site"] = site
    session.info["binding"] = binding
    session.info["config"] = cfg
    session.info["event_def_id"] = event_def_id
    session.info["unique_def_id"] = unique_def_id
    try:
        yield session
    finally:
        session.rollback()
        session.close()
        reset_db_state()
        get_settings.cache_clear()


def _meta_ok() -> dict[str, Any]:
    return {
        "property_id": PROPERTY_ID,
        "timezone": "UTC",
        "currency": "USD",
    }


def _landing_row(
    *,
    path: str = "/",
    channel: str = "Organic Search",
    event: str = "generate_lead",
    sessions: int = 1,
    event_count: int = 1,
    value: float | None = None,
) -> dict[str, Any]:
    return {
        "raw_path": path,
        "channel_group": channel,
        "event_name": event,
        "sessions": sessions,
        "event_count": event_count,
        "actual_value": Decimal(str(value)) if value is not None else None,
    }


def _inject(
    day: date = DAY,
    rows: list[dict[str, Any]] | None = None,
    *,
    status: str = "complete",
    quality: dict[str, Any] | None = None,
    unique_five_ready: bool = False,
):
    from app.services.google_ga4 import FetchedGa4Day

    return FetchedGa4Day(
        day=day,
        rows=rows if rows is not None else [_landing_row()],
        status=status,
        quality_flags=quality or {},
        unique_five_ready=unique_five_ready,
    )


def _run_sync(
    db: Session,
    *,
    days=None,
    property_metadata: dict[str, Any] | None = None,
    sync_batch_id: uuid.UUID | None = None,
):
    from app.services.google_ga4 import sync_ga4_site

    transport = httpx.MockTransport(
        lambda r: httpx.Response(200, json={"access_token": ACCESS_TOKEN, "expires_in": 3600})
    )
    with httpx.Client(transport=transport) as client:
        return sync_ga4_site(
            db,
            site_id=db.info["site"].id,
            start_date=DAY,
            end_date=DAY,
            http_client=client,
            sleep=lambda _s: None,
            credential_encrypt_key=ENCRYPT_KEY,
            sync_batch_id=sync_batch_id,
            property_metadata=property_metadata or _meta_ok(),
            injected_days=days if days is not None else [_inject()],
        )


def _add_raw(
    db: Session,
    *,
    path: str,
    channel: str,
    event_name: str,
    def_id: uuid.UUID,
    config_version: int,
    binding_id: uuid.UUID,
    key_name: str,
    key_value: str,
    day: date = DAY,
    observed_at: datetime | None = None,
    sync_batch_id: uuid.UUID | None = None,
):
    from app.models import Ga4LandingEventRaw

    raw = Ga4LandingEventRaw(
        id=uuid.uuid4(),
        site_id=db.info["site"].id,
        date=day,
        raw_path=path,
        channel_group=channel,
        event_name=event_name,
        conversion_definition_id=def_id,
        config_version=config_version,
        dedupe_key_name=key_name,
        dedupe_key_value=key_value,
        event_value=Decimal("10"),
        source_currency="USD",
        ga4_binding_id=binding_id,
        sync_batch_id=sync_batch_id or uuid.uuid4(),
        property_timezone_at_write="UTC",
        session_id="s1",
        session_landing_path=path,
        source_observation_id=str(uuid.uuid4()),
        counts_toward_known=True,
        observed_at=observed_at or datetime(2026, 11, 15, 12, 0, tzinfo=timezone.utc),
    )
    db.add(raw)
    db.flush()
    return raw


# --- Capability / definition status ---


@requires_postgres
def test_event_count_with_unique_unsupported_can_complete(db: Session):
    from app.models import Ga4DefinitionDateStatus
    from app.services.coverage import known_zero_allowed

    _run_sync(
        db,
        days=[_inject(unique_five_ready=False, quality={})],
    )
    row = db.scalar(
        select(Ga4DefinitionDateStatus).where(
            Ga4DefinitionDateStatus.conversion_definition_id
            == db.info["event_def_id"],
            Ga4DefinitionDateStatus.date == DAY,
        )
    )
    assert row is not None
    assert row.requested_counting_mode == "event_count"
    assert row.event_level_unique_capability == "unsupported"
    assert row.aggregate_count_capability == "ready"
    assert row.status == "complete"
    assert known_zero_allowed(
        db,
        site_id=db.info["site"].id,
        day=DAY,
        conversion_definition_id=db.info["event_def_id"],
        config_version=db.info["config"].version,
    )


@requires_postgres
def test_unique_with_unique_unsupported_not_known_zero(db: Session):
    from app.models import Ga4DefinitionDateStatus
    from app.services.coverage import known_zero_allowed

    _run_sync(db, days=[_inject(unique_five_ready=False)])
    row = db.scalar(
        select(Ga4DefinitionDateStatus).where(
            Ga4DefinitionDateStatus.conversion_definition_id
            == db.info["unique_def_id"],
            Ga4DefinitionDateStatus.date == DAY,
        )
    )
    assert row is not None
    assert row.status == "partial"
    assert row.event_level_unique_capability == "unsupported"
    assert not known_zero_allowed(
        db,
        site_id=db.info["site"].id,
        day=DAY,
        conversion_definition_id=db.info["unique_def_id"],
        config_version=db.info["config"].version,
    )


@requires_postgres
def test_missing_definition_date_status_not_known_zero(db: Session):
    from app.services.coverage import known_zero_allowed

    assert not known_zero_allowed(
        db,
        site_id=db.info["site"].id,
        day=DAY,
        conversion_definition_id=db.info["event_def_id"],
        config_version=db.info["config"].version,
    )


@requires_postgres
def test_capability_quality_gates_sampling_forces_partial(db: Session):
    from app.models import Ga4DefinitionDateStatus, SourceDateCoverage
    from app.services.coverage import DATASET_GA4_LANDING_EVENT

    _run_sync(
        db,
        days=[_inject(quality={"sampling": True}, status="partial")],
    )
    cov = db.scalar(
        select(SourceDateCoverage).where(
            SourceDateCoverage.dataset == DATASET_GA4_LANDING_EVENT
        )
    )
    assert cov is not None
    assert cov.status == "partial"
    event_status = db.scalar(
        select(Ga4DefinitionDateStatus).where(
            Ga4DefinitionDateStatus.conversion_definition_id
            == db.info["event_def_id"]
        )
    )
    assert event_status is not None
    assert event_status.status == "partial"
    assert event_status.aggregate_count_capability == "degraded"


@requires_postgres
def test_two_definitions_independent(db: Session):
    from app.models import Ga4DefinitionDateStatus

    _run_sync(db, days=[_inject(unique_five_ready=False)])
    statuses = list(
        db.scalars(
            select(Ga4DefinitionDateStatus).where(
                Ga4DefinitionDateStatus.site_id == db.info["site"].id,
                Ga4DefinitionDateStatus.date == DAY,
            )
        )
    )
    assert len(statuses) == 2
    by_id = {s.conversion_definition_id: s for s in statuses}
    assert by_id[db.info["event_def_id"]].status == "complete"
    assert by_id[db.info["unique_def_id"]].status == "partial"


@requires_postgres
def test_timezone_mismatch_cannot_complete(db: Session):
    from app.models import SourceDateCoverage, Site
    from app.services.coverage import DATASET_GA4_LANDING_EVENT

    site = db.get(Site, db.info["site"].id)
    assert site is not None
    site.timezone = "America/New_York"
    db.flush()

    _run_sync(
        db,
        days=[_inject(status="complete")],
        property_metadata=_meta_ok(),
    )
    cov = db.scalar(
        select(SourceDateCoverage).where(
            SourceDateCoverage.dataset == DATASET_GA4_LANDING_EVENT
        )
    )
    assert cov is not None
    assert cov.status != "complete"
    assert cov.quality_flags.get("timezone_mismatch") or cov.reason == "timezone_mismatch"


@requires_postgres
def test_property_change_creates_new_binding_id(db: Session):
    from app.models import SiteConfigVersion, SiteGoogleBinding

    old_id = db.info["binding"].id
    result = _run_sync(
        db,
        property_metadata={
            "property_id": "properties/999999",
            "timezone": "UTC",
            "currency": "USD",
        },
    )
    assert result["binding_id"] != old_id
    new_binding = db.get(SiteGoogleBinding, result["binding_id"])
    assert new_binding is not None
    assert new_binding.ga4_property_id == "properties/999999"
    assert new_binding.binding_version == 2
    old = db.get(SiteGoogleBinding, old_id)
    assert old is not None
    assert old.valid_to is not None
    versions = list(
        db.scalars(
            select(SiteConfigVersion).where(
                SiteConfigVersion.site_id == db.info["site"].id
            )
        )
    )
    assert len(versions) >= 2
    assert max(v.version for v in versions) == result["config_version"]


# --- Attribution / outbox / scope ---


@requires_postgres
def test_unique_across_landing_pages_not_double_counted(db: Session):
    from app.services.dedupe_attribution import (
        attribute_raw_events,
        claimed_unique_paths,
        write_conversion_daily_from_attribution,
    )

    site = db.info["site"]
    binding = db.info["binding"]
    cfg = db.info["config"]
    def_id = db.info["unique_def_id"]
    t0 = datetime(2026, 11, 15, 10, 0, tzinfo=timezone.utc)
    t1 = datetime(2026, 11, 15, 11, 0, tzinfo=timezone.utc)
    r1 = _add_raw(
        db,
        path="/a",
        channel="Organic Search",
        event_name="purchase",
        def_id=def_id,
        config_version=cfg.version,
        binding_id=binding.id,
        key_name="transaction_id",
        key_value="TX-1",
        observed_at=t0,
    )
    r2 = _add_raw(
        db,
        path="/b",
        channel="Organic Search",
        event_name="purchase",
        def_id=def_id,
        config_version=cfg.version,
        binding_id=binding.id,
        key_name="transaction_id",
        key_value="TX-1",
        observed_at=t1,
    )
    result = attribute_raw_events(
        db,
        site_id=site.id,
        conversion_definition_id=def_id,
        config_version=cfg.version,
        event_name="purchase",
        raw_events=[r1, r2],
    )
    assert result["winners"] == 1
    paths = claimed_unique_paths(
        db,
        site_id=site.id,
        conversion_definition_id=def_id,
        config_version=cfg.version,
        day=DAY,
    )
    assert paths == ["/a"]
    rows = write_conversion_daily_from_attribution(
        db,
        site_id=site.id,
        day=DAY,
        conversion_definition_id=def_id,
        config_version=cfg.version,
        event_name="purchase",
        attribution_revision=result["revision"],
        aggregate_cap="ready",
        unique_cap="ready",
    )
    assert sum(r.event_count for r in rows) == 1


@requires_postgres
def test_attribution_invalidation_enqueues_outbox(db: Session):
    from app.models import Ga4AttributionRevision, Ga4RecomputeOutbox, SiteValueHead
    from app.services.dedupe_attribution import attribute_raw_events

    site = db.info["site"]
    binding = db.info["binding"]
    cfg = db.info["config"]
    def_id = db.info["unique_def_id"]
    r1 = _add_raw(
        db,
        path="/a",
        channel="Organic Search",
        event_name="purchase",
        def_id=def_id,
        config_version=cfg.version,
        binding_id=binding.id,
        key_name="transaction_id",
        key_value="TX-2",
        observed_at=datetime(2026, 11, 15, 10, 0, tzinfo=timezone.utc),
    )
    first = attribute_raw_events(
        db,
        site_id=site.id,
        conversion_definition_id=def_id,
        config_version=cfg.version,
        event_name="purchase",
        raw_events=[r1],
    )
    assert first["outbox_id"] is not None
    r2 = _add_raw(
        db,
        path="/b",
        channel="Organic Search",
        event_name="purchase",
        def_id=def_id,
        config_version=cfg.version,
        binding_id=binding.id,
        key_name="transaction_id",
        key_value="TX-2",
        observed_at=datetime(2026, 11, 14, 9, 0, tzinfo=timezone.utc),
        day=date(2026, 11, 14),
    )
    second = attribute_raw_events(
        db,
        site_id=site.id,
        conversion_definition_id=def_id,
        config_version=cfg.version,
        event_name="purchase",
        raw_events=[r2, r1],
    )
    assert second["revision"] > first["revision"]
    rev = db.get(
        Ga4AttributionRevision, (site.id, def_id, cfg.version)
    )
    assert rev is not None
    assert rev.revision == second["revision"]
    outboxes = list(
        db.scalars(
            select(Ga4RecomputeOutbox).where(
                Ga4RecomputeOutbox.conversion_definition_id == def_id
            )
        )
    )
    assert outboxes
    head = db.get(SiteValueHead, (site.id, "organic", 28))
    assert head is not None
    assert head.is_stale is True


@requires_postgres
def test_cross_day_recompute_merges_outbox_dates(db: Session):
    from app.models import Ga4RecomputeOutbox
    from app.services.dedupe_attribution import enqueue_ga4_outbox

    site = db.info["site"]
    def_id = db.info["unique_def_id"]
    cfg = db.info["config"]
    o1 = enqueue_ga4_outbox(
        db,
        site_id=site.id,
        conversion_definition_id=def_id,
        config_version=cfg.version,
        affected_dates=[DAY],
        attribution_revision=1,
    )
    o2 = enqueue_ga4_outbox(
        db,
        site_id=site.id,
        conversion_definition_id=def_id,
        config_version=cfg.version,
        affected_dates=[DAY2],
        attribution_revision=2,
    )
    assert o1.id == o2.id
    assert set(o2.affected_dates) == {DAY, DAY2}
    assert o2.payload_version == 2
    assert (
        db.scalar(
            select(func.count()).select_from(Ga4RecomputeOutbox).where(
                Ga4RecomputeOutbox.status == "pending"
            )
        )
        == 1
    )


@requires_postgres
def test_outbox_leased_merge_creates_successor(db: Session):
    from app.models import Ga4RecomputeOutbox
    from app.services.dedupe_attribution import enqueue_ga4_outbox

    site = db.info["site"]
    def_id = db.info["unique_def_id"]
    cfg = db.info["config"]
    first = enqueue_ga4_outbox(
        db,
        site_id=site.id,
        conversion_definition_id=def_id,
        config_version=cfg.version,
        affected_dates=[DAY],
        attribution_revision=1,
    )
    first.status = "leased"
    first.lease_owner = "worker-1"
    first.lease_until = datetime.now(timezone.utc) + timedelta(minutes=1)
    db.flush()
    second = enqueue_ga4_outbox(
        db,
        site_id=site.id,
        conversion_definition_id=def_id,
        config_version=cfg.version,
        affected_dates=[DAY2],
        attribution_revision=2,
    )
    assert second.id != first.id
    assert second.status == "pending"
    assert second.affected_dates == [DAY2]
    db.refresh(first)
    assert first.status == "superseded"
    assert first.successor_outbox_id == second.id
    assert first.affected_dates == [DAY]


@requires_postgres
def test_max_key_epoch_does_not_mask_revision_stale(db: Session):
    """Revision bumps even when max(attribution_epoch) stays unchanged across keys."""
    from app.models import Ga4AttributionRevision, Ga4DedupeAttribution
    from app.services.dedupe_attribution import attribute_raw_events

    site = db.info["site"]
    binding = db.info["binding"]
    cfg = db.info["config"]
    def_id = db.info["unique_def_id"]
    r_a = _add_raw(
        db,
        path="/a",
        channel="Organic Search",
        event_name="purchase",
        def_id=def_id,
        config_version=cfg.version,
        binding_id=binding.id,
        key_name="transaction_id",
        key_value="A",
    )
    r_b = _add_raw(
        db,
        path="/b",
        channel="Organic Search",
        event_name="purchase",
        def_id=def_id,
        config_version=cfg.version,
        binding_id=binding.id,
        key_name="transaction_id",
        key_value="B",
    )
    attribute_raw_events(
        db,
        site_id=site.id,
        conversion_definition_id=def_id,
        config_version=cfg.version,
        event_name="purchase",
        raw_events=[r_a, r_b],
    )
    # Manually inflate epoch on B so max(epoch) is high
    b_attr = db.scalar(
        select(Ga4DedupeAttribution).where(
            Ga4DedupeAttribution.dedupe_key_value == "B"
        )
    )
    assert b_attr is not None
    b_attr.attribution_epoch = 99
    db.flush()
    rev_before = db.get(Ga4AttributionRevision, (site.id, def_id, cfg.version))
    assert rev_before is not None
    before = int(rev_before.revision)

    # Change only key A winner path via earlier observation on another path
    r_a2 = _add_raw(
        db,
        path="/a2",
        channel="Organic Search",
        event_name="purchase",
        def_id=def_id,
        config_version=cfg.version,
        binding_id=binding.id,
        key_name="transaction_id",
        key_value="A",
        observed_at=datetime(2026, 11, 15, 8, 0, tzinfo=timezone.utc),
    )
    attribute_raw_events(
        db,
        site_id=site.id,
        conversion_definition_id=def_id,
        config_version=cfg.version,
        event_name="purchase",
        raw_events=[r_a2, r_a, r_b],
    )
    rev_after = db.get(Ga4AttributionRevision, (site.id, def_id, cfg.version))
    assert rev_after is not None
    assert int(rev_after.revision) == before + 1
    epochs = [
        int(e)
        for e in db.scalars(
            select(Ga4DedupeAttribution.attribution_epoch).where(
                Ga4DedupeAttribution.conversion_definition_id == def_id
            )
        )
    ]
    assert max(epochs) == 99  # max epoch unchanged for untouched key
    assert int(rev_after.revision) != max(epochs)


@requires_postgres
def test_dates_before_scope_start_remain_partial(db: Session):
    from app.services.dedupe_attribution import (
        evaluate_definitions_for_day,
        issue_scope_proof,
        scope_complete_for_day,
    )
    from app.services.coverage import record_coverage, content_fingerprint, DATASET_GA4_LANDING_EVENT

    site = db.info["site"]
    binding = db.info["binding"]
    cfg = db.info["config"]
    def_id = db.info["unique_def_id"]
    # Coverage only from Nov 15; definition effective Nov 1
    for d in (DAY, DAY2):
        record_coverage(
            db,
            site_id=site.id,
            source="ga4",
            dataset=DATASET_GA4_LANDING_EVENT,
            day=d,
            status="complete",
            sync_batch_id=uuid.uuid4(),
            batch_fingerprint=content_fingerprint({"d": d.isoformat()}),
            ga4_binding_id=binding.id,
            ga4_binding_version=binding.binding_version,
        )
    issue_scope_proof(
        db,
        site_id=site.id,
        conversion_definition_id=def_id,
        config_version=cfg.version,
        ga4_binding_id=binding.id,
        ga4_binding_version=binding.binding_version,
        scope_start_date=DAY,
        scope_end_date=DAY2,
        property_id=PROPERTY_ID,
        property_timezone="UTC",
    )
    early = date(2026, 11, 3)
    assert not scope_complete_for_day(
        db,
        site_id=site.id,
        conversion_definition_id=def_id,
        config_version=cfg.version,
        day=early,
    )
    rows = evaluate_definitions_for_day(
        db,
        site_id=site.id,
        day=early,
        config_version=cfg.version,
        definitions=[
            d
            for d in cfg.snapshot_json["conversion_definitions"]
            if d["id"] == str(def_id)
        ],
        quality_flags={},
        source_status="complete",
        unique_five_ready=True,
    )
    assert rows[0].status == "partial"


@requires_postgres
def test_incomplete_scope_keeps_unique_partial(db: Session):
    from app.services.dedupe_attribution import evaluate_definitions_for_day

    cfg = db.info["config"]
    def_id = db.info["unique_def_id"]
    rows = evaluate_definitions_for_day(
        db,
        site_id=db.info["site"].id,
        day=DAY,
        config_version=cfg.version,
        definitions=[
            d
            for d in cfg.snapshot_json["conversion_definitions"]
            if d["id"] == str(def_id)
        ],
        quality_flags={},
        source_status="complete",
        unique_five_ready=True,
    )
    assert rows[0].status == "partial"
    assert rows[0].reason == "scope_incomplete_or_before_start"


@requires_postgres
def test_source_coverage_change_invalidates_dedupe_scope_coverage(db: Session):
    from app.models import Ga4DedupeScopeCoverageHead, Ga4DedupeScopeProof, Ga4RecomputeOutbox
    from app.services.coverage import (
        DATASET_GA4_LANDING_EVENT,
        content_fingerprint,
        record_coverage,
    )
    from app.services.dedupe_attribution import issue_scope_proof

    site = db.info["site"]
    binding = db.info["binding"]
    cfg = db.info["config"]
    def_id = db.info["unique_def_id"]
    record_coverage(
        db,
        site_id=site.id,
        source="ga4",
        dataset=DATASET_GA4_LANDING_EVENT,
        day=DAY,
        status="complete",
        sync_batch_id=uuid.uuid4(),
        batch_fingerprint=content_fingerprint({"v": 1}),
        ga4_binding_id=binding.id,
        ga4_binding_version=binding.binding_version,
    )
    issue_scope_proof(
        db,
        site_id=site.id,
        conversion_definition_id=def_id,
        config_version=cfg.version,
        ga4_binding_id=binding.id,
        ga4_binding_version=binding.binding_version,
        scope_start_date=DAY,
        scope_end_date=DAY,
        property_id=PROPERTY_ID,
        property_timezone="UTC",
    )
    head = db.get(Ga4DedupeScopeCoverageHead, (site.id, def_id, cfg.version))
    assert head is not None
    assert head.is_stale is False
    old_proof_id = head.current_proof_id

    # Resync changes coverage generation → invalidate, then re-issue complete proof
    _run_sync(
        db,
        days=[_inject(rows=[_landing_row(path="/new")])],
        sync_batch_id=uuid.uuid4(),
    )
    db.refresh(head)
    assert head.current_proof_id != old_proof_id
    new_proof = db.get(Ga4DedupeScopeProof, head.current_proof_id)
    assert new_proof is not None
    assert int(new_proof.reconciliation_generation) >= 2
    # Invalidation enqueued an outbox for the affected definition
    assert (
        db.scalar(
            select(func.count()).select_from(Ga4RecomputeOutbox).where(
                Ga4RecomputeOutbox.conversion_definition_id == def_id,
                Ga4RecomputeOutbox.status == "pending",
            )
        )
        >= 1
    )


@requires_postgres
def test_ga4_sync_issues_and_advances_scope_proof(db: Session):
    """Production sync path issues scope proof when landing coverage is complete."""
    from app.models import (
        Ga4DedupeScopeCoverageHead,
        Ga4DedupeScopeProof,
        Ga4DefinitionDateStatus,
    )

    site = db.info["site"]
    cfg = db.info["config"]
    def_id = db.info["unique_def_id"]

    assert db.get(Ga4DedupeScopeCoverageHead, (site.id, def_id, cfg.version)) is None

    _run_sync(
        db,
        days=[_inject(unique_five_ready=True)],
        sync_batch_id=uuid.uuid4(),
    )
    head = db.get(Ga4DedupeScopeCoverageHead, (site.id, def_id, cfg.version))
    assert head is not None
    assert head.is_stale is False
    assert head.current_proof_id is not None
    proof1 = db.get(Ga4DedupeScopeProof, head.current_proof_id)
    assert proof1 is not None
    assert proof1.status == "complete"
    assert proof1.scope_start_date == DAY
    assert proof1.scope_end_date == DAY
    assert int(proof1.reconciliation_generation) == 1

    status = db.scalar(
        select(Ga4DefinitionDateStatus).where(
            Ga4DefinitionDateStatus.site_id == site.id,
            Ga4DefinitionDateStatus.date == DAY,
            Ga4DefinitionDateStatus.conversion_definition_id == def_id,
            Ga4DefinitionDateStatus.config_version == cfg.version,
        )
    )
    assert status is not None
    assert status.status == "complete"

    # Second sync with content change advances reconciliation generation
    _run_sync(
        db,
        days=[_inject(rows=[_landing_row(path="/p2")], unique_five_ready=True)],
        sync_batch_id=uuid.uuid4(),
    )
    db.refresh(head)
    proof2 = db.get(Ga4DedupeScopeProof, head.current_proof_id)
    assert proof2 is not None
    assert proof2.id != proof1.id
    assert int(proof2.reconciliation_generation) == 2


@requires_postgres
def test_apply_ga4_slices_blocking_outbox_ids_are_batch_scoped(db: Session):
    """Value enqueue blockers are only outboxes touched in this sync batch."""
    from app.models import Ga4RecomputeOutbox, ValueRecomputeQueue
    from app.services.dedupe_attribution import enqueue_ga4_outbox

    site = db.info["site"]
    cfg = db.info["config"]
    foreign = enqueue_ga4_outbox(
        db,
        site_id=site.id,
        conversion_definition_id=db.info["event_def_id"],
        config_version=cfg.version,
        affected_dates=[DAY],
        attribution_revision=1,
        enqueue_value=False,
    )
    assert foreign.status == "pending"

    # First sync: coverage gen=1 → no invalidation → blockers must stay empty
    # (must not attach unrelated site-pending outboxes).
    result = _run_sync(db, sync_batch_id=uuid.uuid4())
    assert result["blocking_ga4_outbox_ids"] == []
    queue = db.scalar(
        select(ValueRecomputeQueue)
        .where(
            ValueRecomputeQueue.site_id == site.id,
            ValueRecomputeQueue.status == "pending",
        )
        .order_by(ValueRecomputeQueue.created_at.desc())
    )
    assert queue is not None
    assert foreign.id not in (queue.blocking_ga4_outbox_ids or [])

    # Second sync invalidates unique scope → blockers are only batch-touched ids
    result2 = _run_sync(
        db,
        days=[_inject(rows=[_landing_row(path="/x")])],
        sync_batch_id=uuid.uuid4(),
    )
    blockers = {uuid.UUID(x) for x in result2["blocking_ga4_outbox_ids"]}
    assert foreign.id not in blockers
    assert blockers  # at least one outbox from this batch's invalidation
    for oid in blockers:
        row = db.get(Ga4RecomputeOutbox, oid)
        assert row is not None
        assert row.conversion_definition_id == db.info["unique_def_id"]


@requires_postgres
def test_binding_change_invalidates_scope_proof(db: Session):
    from app.models import Ga4DedupeScopeCoverageHead
    from app.services.coverage import (
        DATASET_GA4_LANDING_EVENT,
        content_fingerprint,
        record_coverage,
    )
    from app.services.dedupe_attribution import issue_scope_proof

    site = db.info["site"]
    binding = db.info["binding"]
    cfg = db.info["config"]
    def_id = db.info["unique_def_id"]
    record_coverage(
        db,
        site_id=site.id,
        source="ga4",
        dataset=DATASET_GA4_LANDING_EVENT,
        day=DAY,
        status="complete",
        sync_batch_id=uuid.uuid4(),
        batch_fingerprint=content_fingerprint({"v": 1}),
        ga4_binding_id=binding.id,
        ga4_binding_version=binding.binding_version,
    )
    issue_scope_proof(
        db,
        site_id=site.id,
        conversion_definition_id=def_id,
        config_version=cfg.version,
        ga4_binding_id=binding.id,
        ga4_binding_version=binding.binding_version,
        scope_start_date=DAY,
        scope_end_date=DAY,
        property_id=PROPERTY_ID,
        property_timezone="UTC",
    )
    head = db.get(Ga4DedupeScopeCoverageHead, (site.id, def_id, cfg.version))
    assert head is not None and head.is_stale is False

    _run_sync(
        db,
        property_metadata={
            "property_id": "properties/777",
            "timezone": "UTC",
            "currency": "USD",
        },
    )
    db.refresh(head)
    assert head.is_stale is True


@requires_postgres
def test_sync_batch_atomic_data_and_coverage(ga4_db_engine):
    from app.config import get_settings
    from app.db import reset_db_state
    from app.models import (
        Ga4LandingEventDaily,
        GoogleCredential,
        Site,
        SiteGoogleBinding,
        SourceDateCoverage,
        SourceDateCoverageHistory,
        ValueRecomputeQueue,
    )
    from app.security.token_crypto import encrypt_secret
    from app.services import google_ga4
    from app.services.site_config import save_site_config
    from app.services.url_identity import create_or_advance_identity_rules

    get_settings.cache_clear()
    reset_db_state()
    os.environ["CREDENTIAL_ENCRYPT_KEY"] = ENCRYPT_KEY
    factory = sessionmaker(bind=ga4_db_engine, autoflush=False, autocommit=False)
    site_id = uuid.uuid4()

    with factory() as seed:
        seed.add(
            Site(
                id=site_id,
                name="Atomic",
                domain=f"at-{uuid.uuid4().hex[:8]}.com",
                timezone="UTC",
                currency="USD",
                allowed_hosts=["example.com"],
            )
        )
        seed.flush()
        rules = create_or_advance_identity_rules(
            seed,
            site_id=site_id,
            rules={
                "preferred_host": "example.com",
                "strip_params": [],
                "trailing_slash": "strip",
            },
            algorithm_version="norm-v1",
        )
        binding = SiteGoogleBinding(
            id=uuid.uuid4(),
            site_id=site_id,
            ga4_property_id=PROPERTY_ID,
            ga4_property_currency="USD",
            ga4_property_timezone="UTC",
            binding_version=1,
        )
        seed.add(binding)
        seed.add(
            GoogleCredential(
                site_id=site_id,
                encrypted_refresh_token=encrypt_secret(REFRESH_TOKEN, ENCRYPT_KEY),
                encrypted_access_token=encrypt_secret(ACCESS_TOKEN, ENCRYPT_KEY),
                token_expiry=datetime.now(timezone.utc) + timedelta(hours=1),
                scopes=["https://www.googleapis.com/auth/analytics.readonly"],
            )
        )
        seed.flush()
        save_site_config(
            seed,
            site_id=site_id,
            business_profile={},
            conversion_definitions=[
                {
                    "id": str(uuid.uuid4()),
                    "name": "lead",
                    "event_name": "generate_lead",
                    "counting_mode": "event_count",
                    "value_source": "fixed",
                    "fixed_value": 1,
                    "value_currency": "USD",
                    "necessary": True,
                    "effective_from": "2026-01-01",
                }
            ],
            money_pages=[],
            identity_rules_version=rules.version,
            ga4_binding_id=binding.id,
            ga4_binding_version=1,
        )
        seed.commit()

    real_record = google_ga4.record_coverage

    def boom(*args, **kwargs):
        raise RuntimeError("simulated mid-batch failure")

    transport = httpx.MockTransport(
        lambda r: httpx.Response(200, json={"access_token": ACCESS_TOKEN, "expires_in": 3600})
    )
    with factory() as session:
        with pytest.raises(RuntimeError, match="simulated"):
            with session.begin():
                with httpx.Client(transport=transport) as client:
                    original = google_ga4.record_coverage
                    google_ga4.record_coverage = boom  # type: ignore[assignment]
                    try:
                        google_ga4.sync_ga4_site(
                            session,
                            site_id=site_id,
                            start_date=DAY,
                            end_date=DAY,
                            http_client=client,
                            sleep=lambda _s: None,
                            credential_encrypt_key=ENCRYPT_KEY,
                            property_metadata=_meta_ok(),
                            injected_days=[_inject()],
                        )
                    finally:
                        google_ga4.record_coverage = original

    with factory() as check:
        assert check.scalar(select(func.count()).select_from(Ga4LandingEventDaily)) == 0
        assert check.scalar(select(func.count()).select_from(SourceDateCoverage)) == 0
        assert (
            check.scalar(select(func.count()).select_from(SourceDateCoverageHistory))
            == 0
        )
        assert check.scalar(select(func.count()).select_from(ValueRecomputeQueue)) == 0

    reset_db_state()
    get_settings.cache_clear()
    _ = real_record


@requires_postgres
def test_ga4_outbox_done_does_not_clear_lpv_head(db: Session):
    from app.models import SiteValueHead
    from app.services.dedupe_attribution import enqueue_ga4_outbox, mark_ga4_outbox_done
    from app.services.value_recompute import mark_stale_and_enqueue

    site = db.info["site"]
    mark_stale_and_enqueue(
        db,
        site_id=site.id,
        channel="organic",
        window_days=28,
        reason_codes=["seed"],
        trigger_refs=[{"x": 1}],
        stale_reason="seed",
    )
    head = db.get(SiteValueHead, (site.id, "organic", 28))
    assert head is not None
    head.expected_input_fingerprint = "fp-v1"
    db.flush()

    outbox = enqueue_ga4_outbox(
        db,
        site_id=site.id,
        conversion_definition_id=db.info["unique_def_id"],
        config_version=db.info["config"].version,
        affected_dates=[DAY],
        attribution_revision=3,
    )
    mark_ga4_outbox_done(db, outbox_id=outbox.id)
    db.refresh(head)
    assert head.is_stale is True
    assert outbox.status == "done"


@requires_postgres
def test_old_recompute_worker_cannot_clear_newer_stale_head(db: Session):
    """Restale via mark_stale_and_enqueue bumps fingerprint; old CAS clear fails."""
    from app.models import SiteValueHead
    from app.services.dedupe_attribution import try_clear_lpv_head
    from app.services.value_recompute import mark_stale_and_enqueue

    site = db.info["site"]
    mark_stale_and_enqueue(
        db,
        site_id=site.id,
        channel="organic",
        window_days=28,
        reason_codes=["old"],
        trigger_refs=[{"v": 1}],
        stale_reason="old",
    )
    head = db.get(SiteValueHead, (site.id, "organic", 28))
    assert head is not None
    old_fp = head.expected_input_fingerprint
    assert old_fp.startswith("stale:")

    # Newer restale without manual fingerprint edit
    mark_stale_and_enqueue(
        db,
        site_id=site.id,
        channel="organic",
        window_days=28,
        reason_codes=["newer"],
        trigger_refs=[{"v": 2}],
        stale_reason="newer",
    )
    db.refresh(head)
    new_fp = head.expected_input_fingerprint
    assert new_fp.startswith("stale:")
    assert new_fp != old_fp
    assert head.is_stale is True

    cleared = try_clear_lpv_head(
        db,
        site_id=site.id,
        channel="organic",
        window_days=28,
        expected_input_fingerprint=old_fp,
    )
    assert cleared is False
    db.refresh(head)
    assert head.is_stale is True
    assert head.expected_input_fingerprint == new_fp

    cleared_ok = try_clear_lpv_head(
        db,
        site_id=site.id,
        channel="organic",
        window_days=28,
        expected_input_fingerprint=new_fp,
    )
    assert cleared_ok is True
    db.refresh(head)
    assert head.is_stale is False


@requires_postgres
def test_winner_move_clears_old_lp_conversion_daily(db: Session):
    """Same unique reattributed A→B leaves only B with known contribution."""
    from app.models import Ga4ConversionDaily
    from app.services.dedupe_attribution import (
        attribute_raw_events,
        write_conversion_daily_from_attribution,
    )

    site = db.info["site"]
    binding = db.info["binding"]
    cfg = db.info["config"]
    def_id = db.info["unique_def_id"]
    channel = "Organic Search"
    r_a = _add_raw(
        db,
        path="/a",
        channel=channel,
        event_name="purchase",
        def_id=def_id,
        config_version=cfg.version,
        binding_id=binding.id,
        key_name="transaction_id",
        key_value="TX-MOVE",
        observed_at=datetime(2026, 11, 15, 12, 0, tzinfo=timezone.utc),
    )
    first = attribute_raw_events(
        db,
        site_id=site.id,
        conversion_definition_id=def_id,
        config_version=cfg.version,
        event_name="purchase",
        raw_events=[r_a],
    )
    write_conversion_daily_from_attribution(
        db,
        site_id=site.id,
        day=DAY,
        conversion_definition_id=def_id,
        config_version=cfg.version,
        event_name="purchase",
        attribution_revision=first["revision"],
        aggregate_cap="ready",
        unique_cap="ready",
    )
    assert (
        db.scalar(
            select(func.count()).select_from(Ga4ConversionDaily).where(
                Ga4ConversionDaily.conversion_definition_id == def_id,
                Ga4ConversionDaily.raw_path == "/a",
                Ga4ConversionDaily.row_result_status == "known",
            )
        )
        == 1
    )

    # Earlier observation on /b wins; /a must be cleared from conversion_daily.
    r_b = _add_raw(
        db,
        path="/b",
        channel=channel,
        event_name="purchase",
        def_id=def_id,
        config_version=cfg.version,
        binding_id=binding.id,
        key_name="transaction_id",
        key_value="TX-MOVE",
        observed_at=datetime(2026, 11, 15, 9, 0, tzinfo=timezone.utc),
    )
    second = attribute_raw_events(
        db,
        site_id=site.id,
        conversion_definition_id=def_id,
        config_version=cfg.version,
        event_name="purchase",
        raw_events=[r_b, r_a],
    )
    rows = write_conversion_daily_from_attribution(
        db,
        site_id=site.id,
        day=DAY,
        conversion_definition_id=def_id,
        config_version=cfg.version,
        event_name="purchase",
        attribution_revision=second["revision"],
        aggregate_cap="ready",
        unique_cap="ready",
    )
    assert sum(r.event_count for r in rows) == 1
    assert [r.raw_path for r in rows] == ["/b"]
    assert (
        db.scalar(
            select(func.count()).select_from(Ga4ConversionDaily).where(
                Ga4ConversionDaily.conversion_definition_id == def_id,
                Ga4ConversionDaily.date == DAY,
            )
        )
        == 1
    )
    only = db.scalar(
        select(Ga4ConversionDaily).where(
            Ga4ConversionDaily.conversion_definition_id == def_id,
            Ga4ConversionDaily.date == DAY,
        )
    )
    assert only is not None
    assert only.raw_path == "/b"
    assert only.row_result_status == "known"
    assert only.unique_dedupe_claimed is True


@requires_postgres
def test_source_failed_sets_definition_date_status_failed(db: Session):
    from app.models import Ga4DefinitionDateStatus
    from app.services.dedupe_attribution import evaluate_definitions_for_day

    cfg = db.info["config"]
    rows = evaluate_definitions_for_day(
        db,
        site_id=db.info["site"].id,
        day=DAY,
        config_version=cfg.version,
        definitions=cfg.snapshot_json["conversion_definitions"],
        quality_flags={},  # no quality.failed — source status alone must map
        source_status="failed",
        unique_five_ready=True,
    )
    assert rows
    assert all(r.status == "failed" for r in rows)
    assert all(r.reason == "source_failed" for r in rows)
    stored = list(
        db.scalars(
            select(Ga4DefinitionDateStatus).where(
                Ga4DefinitionDateStatus.site_id == db.info["site"].id,
                Ga4DefinitionDateStatus.date == DAY,
            )
        )
    )
    assert len(stored) == 2
    assert {s.status for s in stored} == {"failed"}


@requires_postgres
def test_revoke_winner_sets_unresolved_and_enqueues_outbox(db: Session):
    from app.models import (
        Ga4AttributionRevision,
        Ga4ConversionDaily,
        Ga4DedupeAttribution,
        Ga4RecomputeOutbox,
    )
    from app.services.dedupe_attribution import (
        attribute_raw_events,
        revoke_attribution,
        write_conversion_daily_from_attribution,
    )

    site = db.info["site"]
    binding = db.info["binding"]
    cfg = db.info["config"]
    def_id = db.info["unique_def_id"]
    raw = _add_raw(
        db,
        path="/a",
        channel="Organic Search",
        event_name="purchase",
        def_id=def_id,
        config_version=cfg.version,
        binding_id=binding.id,
        key_name="transaction_id",
        key_value="TX-REV",
    )
    first = attribute_raw_events(
        db,
        site_id=site.id,
        conversion_definition_id=def_id,
        config_version=cfg.version,
        event_name="purchase",
        raw_events=[raw],
    )
    write_conversion_daily_from_attribution(
        db,
        site_id=site.id,
        day=DAY,
        conversion_definition_id=def_id,
        config_version=cfg.version,
        event_name="purchase",
        attribution_revision=first["revision"],
        aggregate_cap="ready",
        unique_cap="ready",
    )
    rev_before = db.get(Ga4AttributionRevision, (site.id, def_id, cfg.version))
    assert rev_before is not None
    before = int(rev_before.revision)

    revoked = revoke_attribution(
        db,
        site_id=site.id,
        conversion_definition_id=def_id,
        config_version=cfg.version,
        event_name="purchase",
        dedupe_key_name="transaction_id",
        dedupe_key_value="TX-REV",
        reason="revoked",
    )
    assert revoked["status"] == "unresolved"
    assert revoked["outbox_id"] is not None
    assert int(revoked["revision"]) == before + 1

    attr = db.scalar(
        select(Ga4DedupeAttribution).where(
            Ga4DedupeAttribution.dedupe_key_value == "TX-REV"
        )
    )
    assert attr is not None
    assert attr.status == "unresolved"
    assert attr.winner_raw_event_id is None
    assert attr.conflict_reason == "revoked"

    outbox = db.get(Ga4RecomputeOutbox, revoked["outbox_id"])
    assert outbox is not None
    assert outbox.status == "pending"

    # Rematerialize: unresolved has no winners → no known unique contribution.
    rows = write_conversion_daily_from_attribution(
        db,
        site_id=site.id,
        day=DAY,
        conversion_definition_id=def_id,
        config_version=cfg.version,
        event_name="purchase",
        attribution_revision=revoked["revision"],
        aggregate_cap="ready",
        unique_cap="ready",
    )
    assert rows == []
    assert (
        db.scalar(
            select(func.count()).select_from(Ga4ConversionDaily).where(
                Ga4ConversionDaily.conversion_definition_id == def_id,
                Ga4ConversionDaily.date == DAY,
            )
        )
        == 0
    )
