"""Task 13: page value engine + Value Recompute worker."""

from __future__ import annotations

import os
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session, sessionmaker

from tests.postgres_support import DATABASE_URL, POSTGRES_SKIP_REASON, postgres_available

requires_postgres = pytest.mark.skipif(
    not postgres_available(),
    reason=POSTGRES_SKIP_REASON,
)

END = date(2026, 11, 20)
DAY = date(2026, 11, 20)
DAY_PARTIAL = date(2026, 11, 19)
ENCRYPT_KEY = "b" * 64


@pytest.fixture(scope="module")
def value_db_engine():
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
def db(value_db_engine) -> Session:
    from app.config import get_settings
    from app.db import reset_db_state
    from app.models import Site, SiteGoogleBinding
    from app.services.site_config import save_site_config
    from app.services.url_identity import create_or_advance_identity_rules
    from app.services.url_relations import commit_relation_version

    get_settings.cache_clear()
    reset_db_state()
    os.environ["CREDENTIAL_ENCRYPT_KEY"] = ENCRYPT_KEY

    factory = sessionmaker(bind=value_db_engine, autoflush=False, autocommit=False)
    session = factory()
    session.begin()
    site = Site(
        id=uuid.uuid4(),
        name="LPV Site",
        domain=f"lpv-{uuid.uuid4().hex[:8]}.com",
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
    commit_relation_version(session, site_id=site.id)
    binding = SiteGoogleBinding(
        id=uuid.uuid4(),
        site_id=site.id,
        ga4_property_id="properties/999",
        ga4_property_currency="USD",
        ga4_property_timezone="UTC",
        binding_version=1,
    )
    session.add(binding)
    session.flush()
    event_def_id = uuid.uuid4()
    unique_def_id = uuid.uuid4()
    cfg = save_site_config(
        session,
        site_id=site.id,
        business_profile={"name": "LPV"},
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
    session.info["rules"] = rules
    session.info["event_def_id"] = event_def_id
    session.info["unique_def_id"] = unique_def_id
    try:
        yield session
    finally:
        session.rollback()
        session.close()
        reset_db_state()
        get_settings.cache_clear()


def _identity(db: Session, path: str = "/"):
    from app.services.url_identity import upsert_identity

    site = db.info["site"]
    rules = db.info["rules"]
    return upsert_identity(
        db,
        site_id=site.id,
        identity_rules_version=rules.version,
        raw_url=f"https://www.example.com{path}",
        rules=rules.rules_json,
        algorithm_version=rules.normalization_algorithm_version,
    )


def _coverage(
    db: Session,
    *,
    day: date,
    source: str,
    dataset: str,
    status: str = "complete",
    generation_bump: bool = True,
):
    from app.services.coverage import content_fingerprint, record_coverage

    site = db.info["site"]
    binding = db.info["binding"]
    kwargs: dict[str, Any] = {
        "site_id": site.id,
        "source": source,
        "dataset": dataset,
        "day": day,
        "status": status,
        "sync_batch_id": uuid.uuid4(),
        "batch_fingerprint": content_fingerprint(
            {"day": day.isoformat(), "dataset": dataset, "status": status}
        ),
        "quality_flags": {"shards_complete": ["all"]},
    }
    if source == "ga4":
        kwargs["ga4_binding_id"] = binding.id
        kwargs["ga4_binding_version"] = binding.binding_version
    return record_coverage(db, **kwargs)


def _def_status(
    db: Session,
    *,
    day: date,
    def_id: uuid.UUID,
    status: str = "complete",
    mode: str = "event_count",
    aggregate_cap: str = "ready",
    unique_cap: str = "ready",
):
    from app.models import Ga4DefinitionDateStatus

    row = Ga4DefinitionDateStatus(
        id=uuid.uuid4(),
        site_id=db.info["site"].id,
        date=day,
        conversion_definition_id=def_id,
        config_version=db.info["config"].version,
        requested_counting_mode=mode,
        status=status,
        aggregate_count_capability=aggregate_cap,
        event_level_unique_capability=unique_cap,
        evaluated_at=datetime.now(timezone.utc),
        reason=None,
    )
    db.add(row)
    db.flush()
    return row


def _conversion(
    db: Session,
    *,
    day: date,
    path: str,
    def_id: uuid.UUID,
    amount: Decimal | None,
    status: str = "known",
    currency: str | None = "USD",
    identity_id: uuid.UUID | None = None,
    channel_group: str = "Organic Search",
    event_name: str = "generate_lead",
    reasons: list[Any] | None = None,
    attribution_revision: int | None = 0,
):
    from app.models import Ga4ConversionDaily

    row = Ga4ConversionDaily(
        id=uuid.uuid4(),
        site_id=db.info["site"].id,
        date=day,
        raw_path=path,
        channel_group=channel_group,
        event_name=event_name,
        url_identity_id=identity_id,
        conversion_definition_id=def_id,
        config_version=db.info["config"].version,
        event_count=1,
        realized_value_component=amount,
        source_currency=currency,
        unique_dedupe_claimed=False,
        aggregation_only=True,
        row_result_status=status,
        aggregate_count_capability="ready",
        event_level_unique_capability="ready",
        reasons=reasons or [],
        attribution_revision=attribution_revision,
    )
    db.add(row)
    db.flush()
    return row


def _seed_rankable_day(db: Session, day: date) -> None:
    _coverage(db, day=day, source="gsc", dataset="gsc_page", status="complete")
    _coverage(db, day=day, source="ga4", dataset="ga4_landing_event", status="complete")


def _complete_defs_for_day(db: Session, day: date) -> None:
    _def_status(db, day=day, def_id=db.info["event_def_id"], status="complete")
    _def_status(
        db,
        day=day,
        def_id=db.info["unique_def_id"],
        status="complete",
        mode="unique_conversion_id",
    )


# --- Pure helpers ---


def test_normalize_reason_codes_dict_and_str():
    from app.services.page_value import normalize_reason_codes

    assert normalize_reason_codes(
        [{"code": "currency_mismatch", "date": "2026-11-20"}, "partial", {"x": 1}]
    ) == ["currency_mismatch", "partial"]
    assert normalize_reason_codes(["currency_mismatch", "currency_mismatch"]) == [
        "currency_mismatch"
    ]
    assert normalize_reason_codes(None) == []


def test_fingerprint_stable_and_includes_calculation_version():
    from app.services.page_value import CALCULATION_VERSION, fingerprint_manifest

    base = {
        "site_id": "s",
        "channel": "organic",
        "window_days": 28,
        "calculation_version": CALCULATION_VERSION,
        "attribution_revision_by_definition": {"a": 1},
        "source_coverage": {"gsc_page": {"generations": {}, "fingerprint": "x"}},
    }
    assert fingerprint_manifest(base) == fingerprint_manifest(dict(reversed(list(base.items()))))
    other = dict(base)
    other["calculation_version"] = "other"
    assert fingerprint_manifest(base) != fingerprint_manifest(other)


def test_page_day_status_mapping_table():
    from app.services.page_value import page_day_status

    def_id = uuid.uuid4()
    defs = [{"id": str(def_id), "necessary": True}]

    class _S:
        def __init__(self, status: str):
            self.status = status

    assert (
        page_day_status(
            applicable_defs=defs,
            status_by_def={def_id: _S("complete")},
            currency_mismatch=False,
        )
        == "known"
    )
    assert (
        page_day_status(
            applicable_defs=defs,
            status_by_def={def_id: _S("partial")},
            currency_mismatch=False,
        )
        == "partial"
    )
    assert (
        page_day_status(
            applicable_defs=defs,
            status_by_def={def_id: _S("failed")},
            currency_mismatch=False,
        )
        == "failed"
    )
    assert (
        page_day_status(
            applicable_defs=defs,
            status_by_def={def_id: None},
            currency_mismatch=False,
        )
        == "partial"
    )
    assert (
        page_day_status(
            applicable_defs=defs,
            status_by_def={def_id: _S("complete")},
            currency_mismatch=True,
        )
        == "partial"
    )
    assert (
        page_day_status(
            applicable_defs=[],
            status_by_def={},
            currency_mismatch=False,
        )
        == "inactive"
    )


@requires_postgres
def test_cross_lp_same_unique_not_double_counted(db: Session):
    """Winner LP only — loser path must not add to page totals."""
    from app.models import PageValueRow
    from app.services.page_value import recompute_page_values

    site = db.info["site"]
    id_a = _identity(db, "/a")
    id_b = _identity(db, "/b")
    _seed_rankable_day(db, DAY)
    _complete_defs_for_day(db, DAY)
    # Only winner /b has known contribution (attribution already collapsed).
    _conversion(
        db,
        day=DAY,
        path="/b",
        def_id=db.info["unique_def_id"],
        amount=Decimal("100"),
        identity_id=id_b.id,
        event_name="purchase",
    )
    # Ghost / leftover on loser must not be known (simulate cleaned attribution).
    _conversion(
        db,
        day=DAY,
        path="/a",
        def_id=db.info["unique_def_id"],
        amount=Decimal("100"),
        status="unknown",
        identity_id=id_a.id,
        event_name="purchase",
    )

    snap = recompute_page_values(
        db, site_id=site.id, channel="organic", window_days=1, end_date=END
    )
    rows = {
        r.url_identity_id: r
        for r in db.scalars(
            select(PageValueRow).where(PageValueRow.snapshot_id == snap.id)
        )
    }
    assert rows[id_b.id].landing_page_realized_value == Decimal("100.0000")
    assert rows[id_a.id].landing_page_realized_value in (None, Decimal("0.0000"))
    assert (rows[id_a.id].landing_page_realized_value or 0) == 0


@requires_postgres
def test_historical_recompute_pins_full_version_set(db: Session):
    from app.services.page_value import (
        CALCULATION_VERSION,
        build_input_manifest,
        recompute_page_values,
    )
    from app.services.url_relations import commit_relation_version

    site = db.info["site"]
    id_home = _identity(db, "/")
    _seed_rankable_day(db, DAY)
    _complete_defs_for_day(db, DAY)
    _conversion(
        db,
        day=DAY,
        path="/",
        def_id=db.info["event_def_id"],
        amount=Decimal("50"),
        identity_id=id_home.id,
    )
    # Advance relation version after seeding — historical pin must keep v1.
    commit_relation_version(db, site_id=site.id)
    manifest = build_input_manifest(
        db, site_id=site.id, channel="organic", window_days=1, end_date=END
    )
    # Force pin to relation version 1 (older than current max=2).
    pinned = dict(manifest)
    pinned["url_relation_version"] = 1
    snap = recompute_page_values(
        db,
        site_id=site.id,
        channel="organic",
        window_days=1,
        end_date=END,
        manifest=pinned,
    )
    assert snap.url_relation_version == 1
    assert snap.config_version == db.info["config"].version
    assert snap.identity_rules_version == db.info["rules"].version
    assert snap.normalization_algorithm_version == "norm-v1"
    assert snap.calculation_version == CALCULATION_VERSION
    assert snap.ga4_binding_id == db.info["binding"].id
    assert snap.input_manifest["url_relation_version"] == 1


@requires_postgres
def test_historical_recompute_fails_if_pinned_version_unavailable(db: Session):
    from app.services.page_value import (
        PinnedVersionUnavailable,
        build_input_manifest,
        recompute_page_values,
    )

    site = db.info["site"]
    manifest = build_input_manifest(
        db, site_id=site.id, channel="organic", window_days=1, end_date=END
    )
    bad = dict(manifest)
    bad["config_version"] = 999
    with pytest.raises(PinnedVersionUnavailable):
        recompute_page_values(
            db,
            site_id=site.id,
            channel="organic",
            window_days=1,
            end_date=END,
            manifest=bad,
        )


@requires_postgres
def test_attribution_invalidation_restale_blocks_old_worker_cas(db: Session):
    from app.models import SiteValueHead
    from app.services.page_value import (
        build_input_manifest,
        cas_clear_site_value_head,
        claim_manifest_on_head,
        recompute_page_values,
    )
    from app.services.value_recompute import mark_stale_and_enqueue

    site = db.info["site"]
    id_home = _identity(db, "/")
    _seed_rankable_day(db, DAY)
    _complete_defs_for_day(db, DAY)
    _conversion(
        db,
        day=DAY,
        path="/",
        def_id=db.info["event_def_id"],
        amount=Decimal("10"),
        identity_id=id_home.id,
    )

    q = mark_stale_and_enqueue(
        db,
        site_id=site.id,
        channel="organic",
        window_days=1,
        reason_codes=["seed"],
        trigger_refs=[{"v": 1}],
        stale_reason="seed",
    )
    head = db.get(SiteValueHead, (site.id, "organic", 1))
    assert head is not None
    observed = head.expected_input_fingerprint
    manifest = build_input_manifest(
        db, site_id=site.id, channel="organic", window_days=1, end_date=END
    )
    claimed = claim_manifest_on_head(
        db,
        site_id=site.id,
        channel="organic",
        window_days=1,
        observed_fingerprint=observed,
        manifest=manifest,
    )
    assert claimed is not None
    snap = recompute_page_values(
        db,
        site_id=site.id,
        channel="organic",
        window_days=1,
        end_date=END,
        manifest=manifest,
    )

    # Newer attribution restale invalidates CAS token.
    mark_stale_and_enqueue(
        db,
        site_id=site.id,
        channel="organic",
        window_days=1,
        reason_codes=["attribution"],
        trigger_refs=[{"v": 2}],
        blocking_ga4_outbox_ids=[uuid.uuid4()],
        stale_reason="attribution",
    )
    cleared = cas_clear_site_value_head(
        db,
        site_id=site.id,
        channel="organic",
        window_days=1,
        expected_input_fingerprint=claimed,
        snapshot=snap,
        manifest=manifest,
    )
    assert cleared is False
    db.refresh(head)
    assert head.is_stale is True
    assert q.status in {"pending", "superseded"}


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
    assert head is not None and head.is_stale is True
    outbox = enqueue_ga4_outbox(
        db,
        site_id=site.id,
        conversion_definition_id=db.info["unique_def_id"],
        config_version=db.info["config"].version,
        affected_dates=[DAY],
        attribution_revision=3,
        channel="organic",
        window_days=28,
    )
    mark_ga4_outbox_done(db, outbox_id=outbox.id)
    db.refresh(head)
    assert head.is_stale is True
    assert outbox.status == "done"


@requires_postgres
def test_value_waits_for_blocking_ga4_outbox(db: Session):
    from app.models import SiteValueHead
    from app.services.dedupe_attribution import enqueue_ga4_outbox
    from app.services.value_recompute import mark_stale_and_enqueue
    from app.workers.tasks_value import lease_value_recompute, process_value_recompute

    site = db.info["site"]
    outbox = enqueue_ga4_outbox(
        db,
        site_id=site.id,
        conversion_definition_id=db.info["event_def_id"],
        config_version=db.info["config"].version,
        affected_dates=[DAY],
        attribution_revision=1,
        channel="organic",
        window_days=1,
        enqueue_value=True,
    )
    # Ensure queue exists even if enqueue_value path differed.
    mark_stale_and_enqueue(
        db,
        site_id=site.id,
        channel="organic",
        window_days=1,
        reason_codes=["blocker"],
        trigger_refs=[{"ga4_outbox_id": str(outbox.id)}],
        blocking_ga4_outbox_ids=[outbox.id],
        stale_reason="blocker",
    )
    leased = lease_value_recompute(db, owner="test-worker")
    assert leased is not None
    result = process_value_recompute(
        db,
        queue_id=leased.id,
        lease_token=str(leased.lease_token),
        owner="test-worker",
        end_date=END,
    )
    assert result["status"] == "wait_blockers"
    head = db.get(SiteValueHead, (site.id, "organic", 1))
    assert head is not None and head.is_stale is True


@requires_postgres
def test_window_one_day_partial_and_failed(db: Session):
    from app.models import PageValueRow
    from app.services.page_value import recompute_page_values

    site = db.info["site"]
    id_home = _identity(db, "/")
    for d in (DAY_PARTIAL, DAY):
        _seed_rankable_day(db, d)
        _conversion(
            db,
            day=d,
            path="/",
            def_id=db.info["event_def_id"],
            amount=Decimal("10"),
            identity_id=id_home.id,
        )

    # Day1 complete, Day2 partial → window partial
    _def_status(db, day=DAY_PARTIAL, def_id=db.info["event_def_id"], status="complete")
    _def_status(
        db,
        day=DAY_PARTIAL,
        def_id=db.info["unique_def_id"],
        status="complete",
        mode="unique_conversion_id",
    )
    _def_status(db, day=DAY, def_id=db.info["event_def_id"], status="partial")
    _def_status(
        db,
        day=DAY,
        def_id=db.info["unique_def_id"],
        status="complete",
        mode="unique_conversion_id",
    )
    snap = recompute_page_values(
        db, site_id=site.id, channel="organic", window_days=2, end_date=END
    )
    row = db.scalar(select(PageValueRow).where(PageValueRow.snapshot_id == snap.id))
    assert row is not None
    assert row.landing_page_realized_value_status == "partial"
    assert row.is_rankable is False


@requires_postgres
def test_window_necessary_failed_maps_to_failed(db: Session):
    from app.models import PageValueRow
    from app.services.page_value import recompute_page_values

    site = db.info["site"]
    id_home = _identity(db, "/")
    for d in (DAY_PARTIAL, DAY):
        _seed_rankable_day(db, d)
        _conversion(
            db,
            day=d,
            path="/",
            def_id=db.info["event_def_id"],
            amount=Decimal("10"),
            identity_id=id_home.id,
        )
        _def_status(
            db,
            day=d,
            def_id=db.info["unique_def_id"],
            status="complete",
            mode="unique_conversion_id",
        )
    _def_status(db, day=DAY_PARTIAL, def_id=db.info["event_def_id"], status="complete")
    _def_status(db, day=DAY, def_id=db.info["event_def_id"], status="failed")

    snap = recompute_page_values(
        db, site_id=site.id, channel="organic", window_days=2, end_date=END
    )
    row = db.scalar(select(PageValueRow).where(PageValueRow.snapshot_id == snap.id))
    assert row is not None
    assert row.landing_page_realized_value_status == "failed"
    assert row.is_rankable is False


@requires_postgres
def test_missing_definition_date_status_is_not_zero(db: Session):
    from app.models import PageValueRow
    from app.services.page_value import recompute_page_values

    site = db.info["site"]
    id_home = _identity(db, "/")
    _seed_rankable_day(db, DAY)
    # Only one of two defs has status → partial, not known+0
    _def_status(db, day=DAY, def_id=db.info["event_def_id"], status="complete")
    _conversion(
        db,
        day=DAY,
        path="/",
        def_id=db.info["event_def_id"],
        amount=Decimal("0"),
        identity_id=id_home.id,
    )
    snap = recompute_page_values(
        db, site_id=site.id, channel="organic", window_days=1, end_date=END
    )
    row = db.scalar(select(PageValueRow).where(PageValueRow.snapshot_id == snap.id))
    assert row is not None
    assert row.landing_page_realized_value_status == "partial"
    assert row.is_rankable is False


@requires_postgres
def test_no_enabled_definitions_not_known_zero(db: Session):
    from app.models import PageValueRow, SiteGoogleBinding
    from app.services.page_value import recompute_page_values
    from app.services.site_config import save_site_config

    site = db.info["site"]
    rules = db.info["rules"]
    binding = db.info["binding"]
    # New config with empty conversion definitions.
    save_site_config(
        db,
        site_id=site.id,
        business_profile={"name": "empty"},
        conversion_definitions=[],
        money_pages=[],
        identity_rules_version=rules.version,
        ga4_binding_id=binding.id,
        ga4_binding_version=binding.binding_version,
    )
    id_home = _identity(db, "/")
    _seed_rankable_day(db, DAY)
    # Even with a synthetic conversion row under old config, new config has no defs.
    snap = recompute_page_values(
        db, site_id=site.id, channel="organic", window_days=1, end_date=END
    )
    rows = list(
        db.scalars(select(PageValueRow).where(PageValueRow.snapshot_id == snap.id))
    )
    # No applicable defs → no known+0 rows pretending completeness.
    for row in rows:
        assert row.landing_page_realized_value_status != "known"
        assert row.is_rankable is False
    # Empty snapshot (no conversion under new config) is also acceptable.
    assert all(r.landing_page_realized_value_status == "unknown" for r in rows) or rows == []
    assert id_home is not None
    assert isinstance(binding, SiteGoogleBinding)


@requires_postgres
def test_currency_mismatch_page_partial(db: Session):
    from app.models import PageValueRow
    from app.services.page_value import recompute_page_values

    site = db.info["site"]
    id_home = _identity(db, "/")
    _seed_rankable_day(db, DAY)
    _complete_defs_for_day(db, DAY)
    _conversion(
        db,
        day=DAY,
        path="/",
        def_id=db.info["event_def_id"],
        amount=Decimal("40"),
        currency="EUR",
        status="currency_mismatch",
        identity_id=id_home.id,
        reasons=[{"code": "currency_mismatch"}],
    )
    snap = recompute_page_values(
        db, site_id=site.id, channel="organic", window_days=1, end_date=END
    )
    row = db.scalar(select(PageValueRow).where(PageValueRow.snapshot_id == snap.id))
    assert row is not None
    assert row.landing_page_realized_value_status == "partial"
    assert row.is_rankable is False
    assert row.reasons == ["currency_mismatch"]
    assert all(isinstance(r, str) for r in row.reasons)


@requires_postgres
def test_unique_unsupported_not_in_known_realized(db: Session):
    from app.models import PageValueRow
    from app.services.page_value import recompute_page_values

    site = db.info["site"]
    id_home = _identity(db, "/")
    _seed_rankable_day(db, DAY)
    _def_status(db, day=DAY, def_id=db.info["event_def_id"], status="complete")
    _def_status(
        db,
        day=DAY,
        def_id=db.info["unique_def_id"],
        status="partial",
        mode="unique_conversion_id",
        unique_cap="unsupported",
    )
    _conversion(
        db,
        day=DAY,
        path="/",
        def_id=db.info["unique_def_id"],
        amount=Decimal("99"),
        status="partial",
        identity_id=id_home.id,
        event_name="purchase",
    )
    snap = recompute_page_values(
        db, site_id=site.id, channel="organic", window_days=1, end_date=END
    )
    row = db.scalar(select(PageValueRow).where(PageValueRow.snapshot_id == snap.id))
    assert row is not None
    assert row.landing_page_realized_value_status == "partial"
    assert row.is_rankable is False
    # Partial contribution must not enter known main-rank amount as known.
    assert row.landing_page_realized_value in (None, Decimal("0.0000"), Decimal("0"))


@requires_postgres
def test_input_manifest_cas_success_path(db: Session):
    from app.models import PageValueRow, SiteValueHead
    from app.services.value_recompute import mark_stale_and_enqueue
    from app.workers.tasks_value import lease_value_recompute, process_value_recompute

    site = db.info["site"]
    id_home = _identity(db, "/")
    _seed_rankable_day(db, DAY)
    _complete_defs_for_day(db, DAY)
    _conversion(
        db,
        day=DAY,
        path="/",
        def_id=db.info["event_def_id"],
        amount=Decimal("50"),
        identity_id=id_home.id,
    )
    mark_stale_and_enqueue(
        db,
        site_id=site.id,
        channel="organic",
        window_days=1,
        reason_codes=["sync"],
        trigger_refs=[{"batch": "1"}],
        stale_reason="sync",
    )
    leased = lease_value_recompute(db, owner="cas-worker")
    assert leased is not None
    result = process_value_recompute(
        db,
        queue_id=leased.id,
        lease_token=str(leased.lease_token),
        owner="cas-worker",
        end_date=END,
    )
    assert result["status"] == "done"
    head = db.get(SiteValueHead, (site.id, "organic", 1))
    assert head is not None
    assert head.is_stale is False
    assert head.current_snapshot_id is not None
    row = db.scalar(
        select(PageValueRow).where(PageValueRow.snapshot_id == head.current_snapshot_id)
    )
    assert row is not None
    assert row.landing_page_realized_value_status == "known"
    assert row.is_rankable is True
    assert row.landing_page_realized_value == Decimal("50.0000")
    assert not hasattr(row, "value_status")


@requires_postgres
def test_manifest_consistent_lock_not_spliced(db: Session):
    """Manifest assembly locks inputs; fingerprint reflects locked coverage gens."""
    from app.services.page_value import build_input_manifest, fingerprint_manifest

    site = db.info["site"]
    _seed_rankable_day(db, DAY)
    m1 = build_input_manifest(
        db, site_id=site.id, channel="organic", window_days=1, end_date=END
    )
    fp1 = fingerprint_manifest(m1)
    # Change coverage generation in same txn after first read would require rebuild.
    _coverage(db, day=DAY, source="gsc", dataset="gsc_page", status="complete")
    m2 = build_input_manifest(
        db, site_id=site.id, channel="organic", window_days=1, end_date=END
    )
    fp2 = fingerprint_manifest(m2)
    assert fp1 != fp2
    assert m2["source_coverage"]["gsc_page"]["generations"][DAY.isoformat()] >= 2


@requires_postgres
def test_is_rankable_requires_known(db: Session):
    from app.models import PageValueRow
    from app.services.page_value import recompute_page_values

    site = db.info["site"]
    id_home = _identity(db, "/")
    _seed_rankable_day(db, DAY)
    _def_status(db, day=DAY, def_id=db.info["event_def_id"], status="partial")
    _def_status(
        db,
        day=DAY,
        def_id=db.info["unique_def_id"],
        status="complete",
        mode="unique_conversion_id",
    )
    _conversion(
        db,
        day=DAY,
        path="/",
        def_id=db.info["event_def_id"],
        amount=Decimal("5"),
        status="partial",
        identity_id=id_home.id,
    )
    snap = recompute_page_values(
        db, site_id=site.id, channel="organic", window_days=1, end_date=END
    )
    row = db.scalar(select(PageValueRow).where(PageValueRow.snapshot_id == snap.id))
    assert row is not None
    assert row.landing_page_realized_value_status == "partial"
    assert row.is_rankable is False


@requires_postgres
def test_scope_gap_day_keeps_unique_partial_window(db: Session):
    """Day without unique definition status (scope gap) → at least partial."""
    from app.models import PageValueRow
    from app.services.page_value import recompute_page_values

    site = db.info["site"]
    id_home = _identity(db, "/")
    for d in (DAY_PARTIAL, DAY):
        _seed_rankable_day(db, d)
        _conversion(
            db,
            day=d,
            path="/",
            def_id=db.info["event_def_id"],
            amount=Decimal("1"),
            identity_id=id_home.id,
        )
        _def_status(db, day=d, def_id=db.info["event_def_id"], status="complete")
    # Only end day has unique status; gap day missing unique status → partial.
    _def_status(
        db,
        day=DAY,
        def_id=db.info["unique_def_id"],
        status="complete",
        mode="unique_conversion_id",
    )
    snap = recompute_page_values(
        db, site_id=site.id, channel="organic", window_days=2, end_date=END
    )
    row = db.scalar(select(PageValueRow).where(PageValueRow.snapshot_id == snap.id))
    assert row is not None
    assert row.landing_page_realized_value_status == "partial"


@requires_postgres
def test_mid_window_effective_defs_inactive_days_not_missing(db: Session):
    """Defs effective only mid-window: pre-effective days without status ≠ missing."""
    from app.models import PageValueRow
    from app.services.page_value import recompute_page_values
    from app.services.site_config import save_site_config

    site = db.info["site"]
    rules = db.info["rules"]
    binding = db.info["binding"]
    mid_def = uuid.uuid4()
    cfg = save_site_config(
        db,
        site_id=site.id,
        business_profile={"name": "mid"},
        conversion_definitions=[
            {
                "id": str(mid_def),
                "name": "mid_lead",
                "event_name": "generate_lead",
                "counting_mode": "event_count",
                "value_source": "fixed",
                "fixed_value": 50,
                "value_currency": "USD",
                "necessary": True,
                "effective_from": END.isoformat(),
                "effective_to": None,
            }
        ],
        money_pages=[],
        identity_rules_version=rules.version,
        ga4_binding_id=binding.id,
        ga4_binding_version=binding.binding_version,
    )
    db.info["config"] = cfg
    id_home = _identity(db, "/")
    day_pre1 = END - timedelta(days=2)
    day_pre2 = END - timedelta(days=1)
    for d in (day_pre1, day_pre2, END):
        _seed_rankable_day(db, d)
    # Only effective day has definition_date_status; inactive days have none.
    _def_status(db, day=END, def_id=mid_def, status="complete")
    _conversion(
        db,
        day=END,
        path="/",
        def_id=mid_def,
        amount=Decimal("50"),
        identity_id=id_home.id,
    )
    snap = recompute_page_values(
        db, site_id=site.id, channel="organic", window_days=3, end_date=END
    )
    row = db.scalar(select(PageValueRow).where(PageValueRow.snapshot_id == snap.id))
    assert row is not None
    assert row.landing_page_realized_value_status == "known"
    assert row.landing_page_realized_value == Decimal("50.0000")
    assert row.is_rankable is True
    assert row.data_completeness["days"][day_pre1.isoformat()]["status"] == "inactive"
    assert row.data_completeness["days"][day_pre2.isoformat()]["status"] == "inactive"


@requires_postgres
def test_currency_mismatch_does_not_contaminate_other_pages(db: Session):
    from app.models import PageValueRow
    from app.services.page_value import recompute_page_values

    site = db.info["site"]
    id_clean = _identity(db, "/clean")
    id_bad = _identity(db, "/bad")
    _seed_rankable_day(db, DAY)
    _complete_defs_for_day(db, DAY)
    _conversion(
        db,
        day=DAY,
        path="/clean",
        def_id=db.info["event_def_id"],
        amount=Decimal("50"),
        identity_id=id_clean.id,
    )
    _conversion(
        db,
        day=DAY,
        path="/bad",
        def_id=db.info["event_def_id"],
        amount=Decimal("40"),
        currency="EUR",
        status="currency_mismatch",
        identity_id=id_bad.id,
        reasons=[{"code": "currency_mismatch"}],
    )
    snap = recompute_page_values(
        db, site_id=site.id, channel="organic", window_days=1, end_date=END
    )
    rows = {
        r.url_identity_id: r
        for r in db.scalars(
            select(PageValueRow).where(PageValueRow.snapshot_id == snap.id)
        )
    }
    assert rows[id_clean.id].landing_page_realized_value_status == "known"
    assert rows[id_clean.id].is_rankable is True
    assert rows[id_clean.id].landing_page_realized_value == Decimal("50.0000")
    assert rows[id_bad.id].landing_page_realized_value_status == "partial"
    assert rows[id_bad.id].is_rankable is False


@requires_postgres
def test_diagnostic_amount_sums_known_days_only(db: Session):
    from app.models import PageValueRow
    from app.services.page_value import recompute_page_values

    site = db.info["site"]
    id_home = _identity(db, "/")
    for d in (DAY_PARTIAL, DAY):
        _seed_rankable_day(db, d)
        _conversion(
            db,
            day=d,
            path="/",
            def_id=db.info["event_def_id"],
            amount=Decimal("10") if d == DAY_PARTIAL else Decimal("20"),
            identity_id=id_home.id,
        )
        _def_status(
            db,
            day=d,
            def_id=db.info["unique_def_id"],
            status="complete",
            mode="unique_conversion_id",
        )
    _def_status(db, day=DAY_PARTIAL, def_id=db.info["event_def_id"], status="complete")
    _def_status(db, day=DAY, def_id=db.info["event_def_id"], status="partial")

    snap = recompute_page_values(
        db, site_id=site.id, channel="organic", window_days=2, end_date=END
    )
    row = db.scalar(select(PageValueRow).where(PageValueRow.snapshot_id == snap.id))
    assert row is not None
    assert row.landing_page_realized_value_status == "partial"
    # Known-day subtotal only (10), not 10+20 from the partial day.
    assert row.landing_page_realized_value == Decimal("10.0000")


@requires_postgres
def test_conversion_rows_filtered_by_pinned_attribution_revision(db: Session):
    from app.models import PageValueRow
    from app.services.page_value import build_input_manifest, recompute_page_values

    site = db.info["site"]
    id_home = _identity(db, "/")
    _seed_rankable_day(db, DAY)
    _complete_defs_for_day(db, DAY)
    _conversion(
        db,
        day=DAY,
        path="/",
        def_id=db.info["event_def_id"],
        amount=Decimal("100"),
        identity_id=id_home.id,
        attribution_revision=1,
    )
    _conversion(
        db,
        day=DAY,
        path="/",
        def_id=db.info["event_def_id"],
        amount=Decimal("50"),
        identity_id=id_home.id,
        attribution_revision=2,
        channel_group="Organic Social",
    )
    manifest = build_input_manifest(
        db, site_id=site.id, channel="organic", window_days=1, end_date=END
    )
    pinned = dict(manifest)
    pinned["attribution_revision_by_definition"] = {
        str(db.info["event_def_id"]): 2,
        str(db.info["unique_def_id"]): 0,
    }
    snap = recompute_page_values(
        db,
        site_id=site.id,
        channel="organic",
        window_days=1,
        end_date=END,
        manifest=pinned,
    )
    row = db.scalar(select(PageValueRow).where(PageValueRow.snapshot_id == snap.id))
    assert row is not None
    assert row.landing_page_realized_value == Decimal("50.0000")
