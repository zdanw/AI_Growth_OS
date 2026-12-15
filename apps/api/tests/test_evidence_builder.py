"""Task 2: Evidence Builder — site_id → immutable evidence_snapshot_json."""

from __future__ import annotations

import json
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

ENCRYPT_KEY = "b" * 64
DATA_THROUGH = date(2026, 11, 20)
DIAGNOSED_AT = datetime(2026, 11, 21, 8, 0, 0, tzinfo=timezone.utc)
WINDOW_DAYS = 28
BASELINE_WINDOW_DAYS = 84
CHANNEL = "organic"
RULESET_VERSION = "ruleset-1.0.0"
RULE_CONFIG_VERSION = 1

VERSION_PIN_KEYS = (
    "site_id",
    "page_value_snapshot_id",
    "input_manifest",
    "input_fingerprint",
    "gsc_coverage_generation",
    "ga4_coverage_generation",
    "crawl_data_version",
    "crawl_fingerprint",
    "config_version",
    "identity_rules_version",
    "normalization_algorithm_version",
    "url_relation_version",
    "calculation_version",
    "diagnosis_rule_config_version",
    "ruleset_version",
    "diagnosed_at",
    "data_through_date",
)


@pytest.fixture(scope="module")
def evidence_db_engine():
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
def db(evidence_db_engine) -> Session:
    from app.config import get_settings
    from app.db import reset_db_state

    get_settings.cache_clear()
    reset_db_state()
    os.environ["CREDENTIAL_ENCRYPT_KEY"] = ENCRYPT_KEY

    factory = sessionmaker(bind=evidence_db_engine, autoflush=False, autocommit=False)
    session = factory()
    session.begin()
    try:
        yield session
    finally:
        session.rollback()
        session.close()
        reset_db_state()
        get_settings.cache_clear()


def _window_dates(end: date = DATA_THROUGH, days: int = WINDOW_DAYS) -> list[date]:
    return [end - timedelta(days=i) for i in range(days - 1, -1, -1)]


def _seed_site_graph(db: Session) -> dict[str, Any]:
    """Minimal site + versions + identities for evidence assembly."""
    from app.models import (
        CrawlJob,
        CrawlUrl,
        MoneyPage,
        PageValueRow,
        PageValueSnapshot,
        Site,
        SiteGoogleBinding,
        SiteValueHead,
        SourceDateCoverage,
        UrlIdentity,
        UrlRelation,
        UrlRelationVersion,
    )
    from app.services.site_config import save_site_config
    from app.services.url_identity import create_or_advance_identity_rules, upsert_identity
    from app.services.url_relations import commit_relation_version, upsert_relation

    site = Site(
        id=uuid.uuid4(),
        name="Evidence Site",
        domain=f"ev-{uuid.uuid4().hex[:8]}.com",
        timezone="UTC",
        currency="USD",
        allowed_hosts=["www.example.com", "example.com"],
    )
    db.add(site)
    db.flush()

    rules = create_or_advance_identity_rules(
        db,
        site_id=site.id,
        rules={
            "preferred_host": "www.example.com",
            "strip_params": ["utm_source"],
            "trailing_slash": "strip",
        },
        algorithm_version="norm-v1",
    )
    commit_relation_version(db, site_id=site.id)

    binding = SiteGoogleBinding(
        id=uuid.uuid4(),
        site_id=site.id,
        ga4_property_id="properties/42",
        ga4_property_currency="USD",
        ga4_property_timezone="UTC",
        binding_version=1,
    )
    db.add(binding)
    db.flush()

    event_def_id = uuid.uuid4()
    cfg = save_site_config(
        db,
        site_id=site.id,
        business_profile={"name": "Evidence", "brand_name": "EvCo"},
        conversion_definitions=[
            {
                "id": str(event_def_id),
                "name": "lead",
                "event_name": "generate_lead",
                "counting_mode": "event_count",
                "value_source": "fixed",
                "fixed_value": 25,
                "value_currency": "USD",
                "necessary": True,
                "effective_from": "2026-11-01",
                "effective_to": None,
            }
        ],
        money_pages=[],
        identity_rules_version=rules.version,
        ga4_binding_id=binding.id,
        ga4_binding_version=binding.binding_version,
    )

    host = "www.example.com"
    identities: dict[str, UrlIdentity] = {}
    for path in ("/", "/pricing", "/blog", "/noise"):
        identities[path] = upsert_identity(
            db,
            site_id=site.id,
            identity_rules_version=rules.version,
            raw_url=f"https://{host}{path}",
            rules=rules.rules_json,
            algorithm_version=rules.normalization_algorithm_version,
        )
    db.flush()

    # Pin graph edges via versioned snapshot (builder must use this, not runtime).
    # canonical/redirect are traversable identity edges — NOT counted as R3-LINK inbound.
    upsert_relation(
        db,
        site_id=site.id,
        from_identity_id=identities["/blog"].id,
        to_identity_id=identities["/"].id,
        relation_type="canonical",
    )
    upsert_relation(
        db,
        site_id=site.id,
        from_identity_id=identities["/pricing"].id,
        to_identity_id=identities["/"].id,
        relation_type="redirect",
    )
    # Explicit link-like edge (phase-1 allows open relation_type; R3-LINK counts only these).
    upsert_relation(
        db,
        site_id=site.id,
        from_identity_id=identities["/blog"].id,
        to_identity_id=identities["/"].id,
        relation_type="link",
    )
    relation = commit_relation_version(db, site_id=site.id)

    # Runtime graph diverges after pin — builder must ignore this.
    upsert_relation(
        db,
        site_id=site.id,
        from_identity_id=identities["/noise"].id,
        to_identity_id=identities["/pricing"].id,
        relation_type="link",
    )

    for path, category in (("/", "home"), ("/pricing", "product")):
        db.add(
            MoneyPage(
                site_id=site.id,
                raw_url=f"https://{host}{path}",
                url_identity_id=identities[path].id,
                category=category,
            )
        )
    db.flush()

    # Previous LPV snapshot (R3-DROP) — older created_at, includes /blog as rankable.
    prev_snapshot = PageValueSnapshot(
        id=uuid.uuid4(),
        site_id=site.id,
        channel=CHANNEL,
        window_days=WINDOW_DAYS,
        config_version=cfg.version,
        identity_rules_version=rules.version,
        normalization_algorithm_version="norm-v1",
        url_relation_version=relation.version,
        calculation_version="lpv-v1",
        ga4_binding_id=binding.id,
        ga4_binding_version=binding.binding_version,
        input_manifest={"seed": True, "prev": True},
        input_fingerprint="lpv-prev-fp",
        snapshot_hash="lpv-prev-hash",
        created_at=DIAGNOSED_AT - timedelta(days=7),
    )
    db.add(prev_snapshot)
    db.flush()
    for path, value, status, rankable in (
        ("/", Decimal("90.0000"), "known", True),
        ("/blog", Decimal("20.0000"), "known", True),
        ("/pricing", Decimal("10.0000"), "partial", False),
    ):
        db.add(
            PageValueRow(
                snapshot_id=prev_snapshot.id,
                url_identity_id=identities[path].id,
                canonical_url=f"https://{host}{path}",
                landing_page_realized_value=value,
                landing_page_realized_value_status=status,
                data_completeness={"seed": True},
                is_rankable=rankable,
                value_currency="USD",
                reasons=[],
            )
        )

    snapshot = PageValueSnapshot(
        id=uuid.uuid4(),
        site_id=site.id,
        channel=CHANNEL,
        window_days=WINDOW_DAYS,
        config_version=cfg.version,
        identity_rules_version=rules.version,
        normalization_algorithm_version="norm-v1",
        url_relation_version=relation.version,
        calculation_version="lpv-v1",
        ga4_binding_id=binding.id,
        ga4_binding_version=binding.binding_version,
        input_manifest={"seed": True, "window_days": WINDOW_DAYS},
        input_fingerprint="lpv-seed-fp",
        snapshot_hash="lpv-seed-hash",
        created_at=DIAGNOSED_AT,
    )
    db.add(snapshot)
    db.flush()

    row_specs = [
        ("/", Decimal("100.0000"), "known", True),
        ("/pricing", Decimal("40.0000"), "partial", False),
        ("/blog", None, "unknown", False),
    ]
    for path, value, status, rankable in row_specs:
        db.add(
            PageValueRow(
                snapshot_id=snapshot.id,
                url_identity_id=identities[path].id,
                canonical_url=f"https://{host}{path}",
                landing_page_realized_value=value,
                landing_page_realized_value_status=status,
                data_completeness={"seed": True},
                is_rankable=rankable,
                value_currency="USD",
                reasons=[],
            )
        )

    db.add(
        SiteValueHead(
            site_id=site.id,
            channel=CHANNEL,
            window_days=WINDOW_DAYS,
            current_snapshot_id=snapshot.id,
            is_stale=False,
            stale_reason=None,
            expected_definition_revisions={},
            expected_input_manifest={"seed": True},
            expected_input_fingerprint="lpv-seed-fp",
        )
    )

    days = _window_dates()
    baseline_end = DATA_THROUGH - timedelta(days=WINDOW_DAYS)
    baseline_days = _window_dates(end=baseline_end, days=BASELINE_WINDOW_DAYS)
    batch = uuid.uuid4()
    # Leave one GSC day without a coverage row (missing ≠ 0).
    missing_gsc_day = days[3]
    for day in days:
        if day == missing_gsc_day:
            continue
        status = "complete" if day != days[5] else "partial"
        for dataset, gen_base, src in (
            ("gsc_page", 10, "gsc"),
            ("gsc_query", 20, "gsc"),
            ("gsc_query_page", 25, "gsc"),
        ):
            db.add(
                SourceDateCoverage(
                    site_id=site.id,
                    source=src,
                    dataset=dataset,
                    date=day,
                    status=status if dataset == "gsc_page" else "complete",
                    coverage_generation=gen_base + days.index(day),
                    content_fingerprint=f"{dataset}-fp-{day.isoformat()}",
                    sync_batch_id=batch,
                )
            )
        db.add(
            SourceDateCoverage(
                site_id=site.id,
                source="ga4",
                dataset="ga4_landing_event",
                date=day,
                status="complete",
                coverage_generation=30 + days.index(day),
                content_fingerprint=f"ga4-fp-{day.isoformat()}",
                ga4_binding_id=binding.id,
                ga4_binding_version=binding.binding_version,
                sync_batch_id=batch,
            )
        )

    from app.models import Ga4ConversionDaily, GscPageDaily, GscQueryDaily, GscQueryPageDaily

    # Sparse baseline coverage + rows (enough to prove window assembly / fingerprint).
    for day in (baseline_days[0], baseline_days[40], baseline_days[-1]):
        for dataset, gen_base in (
            ("gsc_page", 100),
            ("gsc_query", 110),
            ("gsc_query_page", 120),
        ):
            db.add(
                SourceDateCoverage(
                    site_id=site.id,
                    source="gsc",
                    dataset=dataset,
                    date=day,
                    status="complete",
                    coverage_generation=gen_base,
                    content_fingerprint=f"base-{dataset}-{day.isoformat()}",
                    sync_batch_id=batch,
                )
            )
        db.add(
            GscPageDaily(
                site_id=site.id,
                date=day,
                raw_url=f"https://{host}/",
                url_identity_id=identities["/"].id,
                clicks=1,
                impressions=40,
                ctr=Decimal("0.025000"),
                position=Decimal("6.0000"),
                timezone_at_write="UTC",
                sync_batch_id=batch,
            )
        )
        db.add(
            GscQueryPageDaily(
                site_id=site.id,
                date=day,
                query="evco widget",
                raw_url=f"https://{host}/",
                url_identity_id=identities["/"].id,
                clicks=1,
                impressions=40,
                ctr=Decimal("0.025000"),
                position=Decimal("6.0000"),
                timezone_at_write="UTC",
                sync_batch_id=batch,
            )
        )
        db.add(
            GscQueryDaily(
                site_id=site.id,
                date=day,
                query="evco widget",
                clicks=1,
                impressions=40,
                ctr=Decimal("0.025000"),
                position=Decimal("6.0000"),
                timezone_at_write="UTC",
                sync_batch_id=batch,
            )
        )

    # Candidate page (/) has GSC rows on most days; omit one day entirely (缺行≠0).
    gsc_missing_row_day = days[7]
    for day in days:
        if day in (missing_gsc_day, gsc_missing_row_day):
            continue
        db.add(
            GscPageDaily(
                site_id=site.id,
                date=day,
                raw_url=f"https://{host}/",
                url_identity_id=identities["/"].id,
                clicks=2,
                impressions=100,
                ctr=Decimal("0.020000"),
                position=Decimal("4.5000"),
                timezone_at_write="UTC",
                sync_batch_id=batch,
            )
        )
        db.add(
            GscQueryPageDaily(
                site_id=site.id,
                date=day,
                query="evco widget",
                raw_url=f"https://{host}/",
                url_identity_id=identities["/"].id,
                clicks=1,
                impressions=50,
                ctr=Decimal("0.020000"),
                position=Decimal("5.0000"),
                timezone_at_write="UTC",
                sync_batch_id=batch,
            )
        )
        db.add(
            GscQueryDaily(
                site_id=site.id,
                date=day,
                query="evco widget",
                clicks=1,
                impressions=50,
                ctr=Decimal("0.020000"),
                position=Decimal("5.0000"),
                timezone_at_write="UTC",
                sync_batch_id=batch,
            )
        )
        # Non-candidate noise URL — must be trimmed out of snapshot.
        db.add(
            GscPageDaily(
                site_id=site.id,
                date=day,
                raw_url=f"https://{host}/noise",
                url_identity_id=identities["/noise"].id,
                clicks=9,
                impressions=999,
                ctr=Decimal("0.009000"),
                position=Decimal("20.0000"),
                timezone_at_write="UTC",
                sync_batch_id=batch,
            )
        )

    db.add(
        Ga4ConversionDaily(
            site_id=site.id,
            date=DATA_THROUGH,
            raw_path="/",
            channel_group="Organic Search",
            event_name="generate_lead",
            url_identity_id=identities["/"].id,
            conversion_definition_id=event_def_id,
            config_version=cfg.version,
            event_count=3,
            realized_value_component=Decimal("75.0000"),
            source_currency="USD",
            row_result_status="known",
            aggregate_count_capability="available",
            event_level_unique_capability="unavailable",
            reasons=[],
        )
    )

    crawl_job = CrawlJob(
        id=uuid.uuid4(),
        site_id=site.id,
        status="complete",
        robots_mode="respect",
        sync_batch_id=batch,
        stats_json={"fetched": 2},
        completed_at=DIAGNOSED_AT,
    )
    db.add(crawl_job)
    db.flush()
    db.add(
        CrawlUrl(
            job_id=crawl_job.id,
            url=f"https://{host}/",
            status="fetched",
            http_status=200,
            error=None,
            fetched_at=DIAGNOSED_AT,
        )
    )
    db.add(
        CrawlUrl(
            job_id=crawl_job.id,
            url=f"https://{host}/pricing",
            status="skipped",
            http_status=404,
            error="http_404",
            fetched_at=None,
        )
    )
    # Non-money-page crawl row — trim.
    db.add(
        CrawlUrl(
            job_id=crawl_job.id,
            url=f"https://{host}/noise",
            status="fetched",
            http_status=200,
            error=None,
            fetched_at=DIAGNOSED_AT,
        )
    )
    db.flush()

    return {
        "site": site,
        "binding": binding,
        "config": cfg,
        "rules": rules,
        "relation": relation,
        "snapshot": snapshot,
        "prev_snapshot": prev_snapshot,
        "identities": identities,
        "missing_gsc_day": missing_gsc_day,
        "gsc_missing_row_day": gsc_missing_row_day,
        "crawl_job": crawl_job,
        "event_def_id": event_def_id,
        "baseline_days": baseline_days,
        "host": host,
    }


def _build(db: Session, site_id: uuid.UUID, **overrides: Any) -> dict[str, Any]:
    from app.services.evidence_builder import build_evidence_snapshot

    kwargs = {
        "site_id": site_id,
        "data_through_date": DATA_THROUGH,
        "diagnosed_at": DIAGNOSED_AT,
        "ruleset_version": RULESET_VERSION,
        "diagnosis_rule_config_version": RULE_CONFIG_VERSION,
        "channel": CHANNEL,
        "window_days": WINDOW_DAYS,
    }
    kwargs.update(overrides)
    return build_evidence_snapshot(db, **kwargs)


@requires_postgres
def test_version_pin_checklist_complete(db: Session):
    ctx = _seed_site_graph(db)
    snap = _build(db, ctx["site"].id)

    for key in VERSION_PIN_KEYS:
        assert key in snap, f"missing pin key {key}"
    assert snap["site_id"] == str(ctx["site"].id)
    assert snap["page_value_snapshot_id"] == str(ctx["snapshot"].id)
    assert snap["ruleset_version"] == RULESET_VERSION
    assert snap["diagnosis_rule_config_version"] == RULE_CONFIG_VERSION
    assert snap["data_through_date"] == DATA_THROUGH.isoformat()
    assert snap["config_version"] == ctx["config"].version
    assert snap["identity_rules_version"] == ctx["rules"].version
    assert snap["normalization_algorithm_version"] == "norm-v1"
    assert snap["url_relation_version"] == ctx["relation"].version
    assert snap["calculation_version"] == "lpv-v1"


@requires_postgres
def test_lpv_excludes_partial_and_unknown_keeps_rankable(db: Session):
    ctx = _seed_site_graph(db)
    snap = _build(db, ctx["site"].id)

    lpv_rows = snap["lpv"]["rows"]
    ids = {r["url_identity_id"] for r in lpv_rows}
    assert str(ctx["identities"]["/"].id) in ids
    assert str(ctx["identities"]["/pricing"].id) not in ids  # partial excluded
    assert str(ctx["identities"]["/blog"].id) not in ids  # unknown / not rankable
    for row in lpv_rows:
        assert set(row.keys()) == {"url_identity_id", "value", "rank", "status"}
        assert row["status"] != "partial"


@requires_postgres
def test_lpv_head_stale_only_marks_lpv_unavailable(db: Session):
    from app.models import SiteValueHead

    ctx = _seed_site_graph(db)
    head = db.get(SiteValueHead, (ctx["site"].id, CHANNEL, WINDOW_DAYS))
    assert head is not None
    head.is_stale = True
    head.stale_reason = "inputs_changed"
    db.flush()

    snap = _build(db, ctx["site"].id)
    assert snap["availability"]["lpv"]["available"] is False
    assert snap["availability"]["lpv"]["reason"] == "lpv_stale"
    # Other sources still assembled / not whole-run failure.
    assert snap["availability"]["gsc"]["available"] is not None
    assert "crawl" in snap
    assert "relations" in snap
    assert snap["page_value_snapshot_id"] == str(ctx["snapshot"].id)


@requires_postgres
def test_missing_gsc_day_and_unknown_status_pass_through(db: Session):
    ctx = _seed_site_graph(db)
    snap = _build(db, ctx["site"].id)

    missing = snap["coverage"]["gsc_page"]["missing_dates"]
    assert ctx["missing_gsc_day"].isoformat() in missing
    # Must not invent synthetic complete/zero coverage for the missing day.
    by_date = {
        d["date"]: d for d in snap["coverage"]["gsc_page"]["days"] if "date" in d
    }
    assert ctx["missing_gsc_day"].isoformat() not in by_date or by_date[
        ctx["missing_gsc_day"].isoformat()
    ].get("status") in (None, "missing")

    # Unknown / non-rankable LPV rows are excluded from rankable list but flagged.
    assert snap["lpv"].get("excluded_unknown_count", 0) >= 1
    # Explicit: coverage partial status passes through, never rewritten to complete/0.
    partial_days = [
        d for d in snap["coverage"]["gsc_page"]["days"] if d.get("status") == "partial"
    ]
    assert partial_days, "partial coverage day must be visible in snapshot"


@requires_postgres
def test_missing_gsc_row_not_treated_as_zero(db: Session):
    ctx = _seed_site_graph(db)
    snap = _build(db, ctx["site"].id)

    home_id = str(ctx["identities"]["/"].id)
    page_aggs = snap["gsc"]["page_aggregates"]
    home = next(r for r in page_aggs if r["url_identity_id"] == home_id)
    # Days without a GSC row must appear as absent, not impressions=0.
    assert ctx["gsc_missing_row_day"].isoformat() in home["missing_row_dates"]
    daily = {d["date"]: d for d in home.get("daily", [])}
    if ctx["gsc_missing_row_day"].isoformat() in daily:
        assert daily[ctx["gsc_missing_row_day"].isoformat()].get("impressions") is None
        assert daily[ctx["gsc_missing_row_day"].isoformat()].get("absent") is True


@requires_postgres
def test_same_inputs_same_fingerprint(db: Session):
    ctx = _seed_site_graph(db)
    a = _build(db, ctx["site"].id)
    b = _build(db, ctx["site"].id)
    assert a["input_fingerprint"] == b["input_fingerprint"]
    assert a["input_fingerprint"]
    assert len(a["input_fingerprint"]) == 64


@requires_postgres
def test_source_or_version_change_changes_fingerprint(db: Session):
    from app.models import GscPageDaily

    ctx = _seed_site_graph(db)
    base = _build(db, ctx["site"].id)

    # Version pin change.
    changed_ruleset = _build(db, ctx["site"].id, ruleset_version="ruleset-1.0.1")
    assert changed_ruleset["input_fingerprint"] != base["input_fingerprint"]

    changed_cfg = _build(db, ctx["site"].id, diagnosis_rule_config_version=2)
    assert changed_cfg["input_fingerprint"] != base["input_fingerprint"]

    # Source data change (GSC impressions) — pin a primary-window day.
    row = db.scalars(
        select(GscPageDaily).where(
            GscPageDaily.site_id == ctx["site"].id,
            GscPageDaily.url_identity_id == ctx["identities"]["/"].id,
            GscPageDaily.date == DATA_THROUGH,
        )
    ).first()
    assert row is not None
    row.impressions = row.impressions + 123
    db.flush()
    changed_gsc = _build(db, ctx["site"].id)
    assert changed_gsc["input_fingerprint"] != base["input_fingerprint"]


@requires_postgres
def test_never_reads_runtime_url_relations(db: Session):
    from app.models import UrlRelation

    ctx = _seed_site_graph(db)
    # Runtime has extra link edge to /pricing; pinned version does not.
    runtime_edges = db.scalars(
        select(UrlRelation).where(UrlRelation.site_id == ctx["site"].id)
    ).all()
    assert any(
        e.to_identity_id == ctx["identities"]["/pricing"].id
        and e.relation_type == "link"
        for e in runtime_edges
    )

    snap = _build(db, ctx["site"].id)
    inbound = {
        r["url_identity_id"]: r["inbound_count"] for r in snap["relations"]["inbound"]
    }
    home = str(ctx["identities"]["/"].id)
    pricing = str(ctx["identities"]["/pricing"].id)
    # Only pinned relation_type=link counts; canonical/redirect ignored.
    assert inbound.get(home, 0) == 1
    assert inbound.get(pricing, 0) == 0  # runtime-only link ignored
    assert snap["relations"]["url_relation_version"] == ctx["relation"].version
    assert snap["relations"]["url_relation_version_id"] == str(ctx["relation"].id)
    assert snap["relations"]["inbound_relation_types"] == ["link"]


@requires_postgres
def test_snapshot_trim_and_crawl_field_names(db: Session):
    ctx = _seed_site_graph(db)
    snap = _build(db, ctx["site"].id)

    noise_id = str(ctx["identities"]["/noise"].id)
    page_ids = {r["url_identity_id"] for r in snap["gsc"]["page_aggregates"]}
    assert noise_id not in page_ids

    crawl_urls = {c["url"] for c in snap["crawl"]["pages"]}
    assert any(u.endswith("/") or u.rstrip("/").endswith("example.com") for u in crawl_urls)
    assert not any("/noise" in u for u in crawl_urls)
    for page in snap["crawl"]["pages"]:
        assert "fail_reason" not in page
        assert "attempted_at" not in page
        for key in ("status", "error", "http_status", "word_count", "h2_count", "fetched_at"):
            assert key in page


@requires_postgres
def test_snapshot_too_large_fails_without_truncation(db: Session, monkeypatch: pytest.MonkeyPatch):
    from app.services import evidence_builder as eb

    ctx = _seed_site_graph(db)
    monkeypatch.setattr(eb, "SNAPSHOT_MAX_BYTES", 200)

    with pytest.raises(eb.EvidenceBuildError) as excinfo:
        _build(db, ctx["site"].id)
    assert excinfo.value.reason == "snapshot_too_large"


@requires_postgres
def test_snapshot_json_roundtrip_restores_rule_inputs(db: Session):
    ctx = _seed_site_graph(db)
    snap = _build(db, ctx["site"].id)
    restored = json.loads(json.dumps(snap))
    assert restored["lpv"]["rows"][0]["value"] is not None
    assert restored["gsc"]["page_aggregates"]
    assert restored["gsc"]["baseline"]["page_aggregates"]
    assert restored["ga4"]["conversions"]
    assert restored["coverage"]["gsc_page"]["missing_dates"]
    assert restored["coverage"]["baseline"]["gsc_page"]
    assert restored["relations"]["inbound"]
    assert restored["crawl"]["pages"]
    assert restored["lpv"]["prev_page_value_snapshot_id"] == str(ctx["prev_snapshot"].id)
    assert restored["brand"]["brand_name"] == "EvCo"
    assert restored["money_pages"]


@requires_postgres
def test_gsc_baseline_window_assembled_and_fingerprinted(db: Session):
    ctx = _seed_site_graph(db)
    snap = _build(db, ctx["site"].id)

    baseline = snap["gsc"]["baseline"]
    assert baseline["window"]["days"] == BASELINE_WINDOW_DAYS
    assert baseline["window"]["end"] == (DATA_THROUGH - timedelta(days=WINDOW_DAYS)).isoformat()
    home_id = str(ctx["identities"]["/"].id)
    assert any(r["url_identity_id"] == home_id for r in baseline["page_aggregates"])
    assert "gsc_page" in snap["coverage"]["baseline"]
    assert snap["availability"]["gsc"]["datasets"]
    assert "baseline" in snap["availability"]

    base_fp = snap["input_fingerprint"]
    # Mutate a baseline-only row → fingerprint must change.
    from app.models import GscPageDaily

    row = db.scalars(
        select(GscPageDaily).where(
            GscPageDaily.site_id == ctx["site"].id,
            GscPageDaily.date == ctx["baseline_days"][0],
        )
    ).first()
    assert row is not None
    row.impressions += 77
    db.flush()
    assert _build(db, ctx["site"].id)["input_fingerprint"] != base_fp


@requires_postgres
def test_prev_lpv_snapshot_pinned_for_drop_rule(db: Session):
    ctx = _seed_site_graph(db)
    snap = _build(db, ctx["site"].id)

    assert snap["lpv"]["prev_page_value_snapshot_id"] == str(ctx["prev_snapshot"].id)
    prev_ids = {r["url_identity_id"] for r in snap["lpv"]["prev_rows"]}
    assert str(ctx["identities"]["/"].id) in prev_ids
    assert str(ctx["identities"]["/blog"].id) in prev_ids  # was rankable previously
    assert str(ctx["identities"]["/pricing"].id) not in prev_ids  # partial excluded
    assert "prev_page_value_snapshot_id" in snap["input_manifest"]
    assert "content" not in snap["input_manifest"]

    base_fp = snap["input_fingerprint"]
    # Alter prev rankable value → fingerprint changes.
    from app.models import PageValueRow

    prow = db.scalars(
        select(PageValueRow).where(
            PageValueRow.snapshot_id == ctx["prev_snapshot"].id,
            PageValueRow.url_identity_id == ctx["identities"]["/"].id,
        )
    ).first()
    assert prow is not None
    prow.landing_page_realized_value = Decimal("999.0000")
    db.flush()
    assert _build(db, ctx["site"].id)["input_fingerprint"] != base_fp


@requires_postgres
def test_brand_and_money_pages_pinned_in_fingerprint(db: Session):
    from app.models import BusinessProfile, MoneyPage

    ctx = _seed_site_graph(db)
    snap = _build(db, ctx["site"].id)
    assert snap["brand"]["brand_name"] == "EvCo"
    assert isinstance(snap["brand"]["brand_terms"], list)
    mp_cats = {m["category"] for m in snap["money_pages"]}
    assert "home" in mp_cats and "product" in mp_cats
    for m in snap["money_pages"]:
        assert set(m.keys()) >= {"url_identity_id", "category", "raw_url"}

    base_fp = snap["input_fingerprint"]
    profile = db.scalar(
        select(BusinessProfile).where(BusinessProfile.site_id == ctx["site"].id)
    )
    assert profile is not None
    profile.profile_json = {**dict(profile.profile_json), "brand_name": "OtherBrand"}
    db.flush()
    assert _build(db, ctx["site"].id)["input_fingerprint"] != base_fp

    # Restore brand; change money page category.
    profile.profile_json = {**dict(profile.profile_json), "brand_name": "EvCo"}
    mp = db.scalars(
        select(MoneyPage).where(MoneyPage.site_id == ctx["site"].id)
    ).first()
    assert mp is not None
    mp.category = "landing"
    db.flush()
    assert _build(db, ctx["site"].id)["input_fingerprint"] != base_fp


@requires_postgres
def test_gsc_availability_requires_all_primary_datasets(db: Session):
    ctx = _seed_site_graph(db)
    snap = _build(db, ctx["site"].id)
    gsc_avail = snap["availability"]["gsc"]
    assert set(gsc_avail["datasets"].keys()) >= {
        "gsc_page",
        "gsc_query",
        "gsc_query_page",
    }
    # Seed intentionally leaves one primary gsc_page day missing → overall False.
    assert gsc_avail["datasets"]["gsc_page"]["available"] is False
    assert gsc_avail["available"] is False
    assert gsc_avail["reason"] == "gsc_coverage"
    assert "baseline" in snap["availability"]
    assert set(snap["availability"]["baseline"]["datasets"].keys()) >= {
        "gsc_page",
        "gsc_query",
        "gsc_query_page",
    }


@requires_postgres
def test_input_manifest_has_no_duplicated_content_blob(db: Session):
    ctx = _seed_site_graph(db)
    snap = _build(db, ctx["site"].id)
    manifest = snap["input_manifest"]
    assert "content" not in manifest
    assert "content_fingerprints" in manifest
    # Content lives once at top-level keys.
    assert "lpv" in snap and "gsc" in snap and "money_pages" in snap


def test_inbound_ignores_canonical_redirect_counts_link_only():
    from app.services.evidence_builder import inbound_counts_from_graph

    a, b, c = str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4())
    graph = {
        "edges": [
            {
                "from_identity_id": a,
                "to_identity_id": b,
                "relation_type": "canonical",
                "status": "active",
            },
            {
                "from_identity_id": a,
                "to_identity_id": b,
                "relation_type": "redirect",
                "status": "active",
            },
            {
                "from_identity_id": c,
                "to_identity_id": b,
                "relation_type": "link",
                "status": "active",
            },
        ]
    }
    counts = inbound_counts_from_graph(graph)
    assert counts.get(b) == 1
    assert a not in counts


@requires_postgres
def test_content_metrics_explicitly_unavailable_phase1(db: Session):
    ctx = _seed_site_graph(db)
    snap = _build(db, ctx["site"].id)
    assert snap["availability"]["content_metrics"] == {
        "available": False,
        "reason": "crawl_content_not_persisted_phase1",
    }
    for page in snap["crawl"]["pages"]:
        assert page["word_count"] is None
        assert page["h2_count"] is None
    assert any(
        "R3-CONTENT" in lim or "content metrics" in lim.lower() or "字数" in lim
        for lim in snap["limitations"]
    )
