"""Task 10: server-side claims evidence verification (CHAT_CONTEXT_CONTRACT §3.1)."""

from __future__ import annotations

import os
import uuid

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from tests.postgres_support import DATABASE_URL, POSTGRES_SKIP_REASON, postgres_available

requires_postgres = pytest.mark.skipif(
    not postgres_available(),
    reason=POSTGRES_SKIP_REASON,
)


@pytest.fixture(scope="module")
def verify_db_engine():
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
def db(verify_db_engine) -> Session:
    from app.config import get_settings
    from app.db import reset_db_state

    get_settings.cache_clear()
    reset_db_state()
    os.environ["CREDENTIAL_ENCRYPT_KEY"] = "b" * 64

    factory = __import__("sqlalchemy").orm.sessionmaker(
        bind=verify_db_engine, autoflush=False, autocommit=False
    )
    session = factory()
    session.begin()
    try:
        yield session
    finally:
        session.rollback()
        session.close()
        reset_db_state()
        get_settings.cache_clear()


def _seed_graph(db: Session):
    from tests.test_evidence_builder import _seed_site_graph

    return _seed_site_graph(db)


def _ref(identity_id: uuid.UUID, metric: str = "realized_value") -> dict:
    return {
        "source": "lpv_head",
        "table": "page_value_rows",
        "row_ref": f"url_identity:{identity_id}",
        "metric": metric,
        "window": "snapshot_window",
    }


def _claim(identity_id: uuid.UUID, *, value=None, unit=None, metric="realized_value"):
    return {
        "claim": "首页商业价值断言",
        "value": value,
        "unit": unit,
        "evidence_refs": [_ref(identity_id, metric)],
    }


# --- verified 路径 ---


@requires_postgres
def test_exact_value_claim_is_verified(db: Session):
    from app.services.chat_verify import verify_claims

    ctx = _seed_graph(db)
    home = ctx["identities"]["/"].id
    status, claims = verify_claims(
        db,
        [_claim(home, value=100, unit=None)],
        site_id=ctx["site"].id,
        context_fingerprint="fp",
        lpv_snapshot_id=ctx["snapshot"].id,
    )
    assert status == "verified"
    assert claims[0]["verify"] == "verified"
    assert "verify_reasons" not in claims[0]


@requires_postgres
def test_non_numeric_claim_not_falsely_flagged(db: Session):
    """纯解释性文本（无数值断言）不误报。"""
    from app.services.chat_verify import verify_claims

    ctx = _seed_graph(db)
    home = ctx["identities"]["/"].id
    status, claims = verify_claims(
        db,
        [{"claim": "首页是当前价值最高的落地页", "value": None, "unit": None,
          "evidence_refs": [_ref(home)]}],
        site_id=ctx["site"].id,
        context_fingerprint="fp",
        lpv_snapshot_id=ctx["snapshot"].id,
    )
    assert status == "verified"


# --- 四类必拦截 ---


@requires_postgres
def test_fabricated_value_is_blocked(db: Session):
    from app.services.chat_verify import verify_claims

    ctx = _seed_graph(db)
    home = ctx["identities"]["/"].id  # row value = 100
    status, claims = verify_claims(
        db,
        [_claim(home, value=200)],
        site_id=ctx["site"].id,
        context_fingerprint="fp",
        lpv_snapshot_id=ctx["snapshot"].id,
    )
    assert status == "unverified"
    assert "value_mismatch" in claims[0]["verify_reasons"]


@requires_postgres
def test_cross_site_reference_is_blocked_with_audit(db: Session):
    from app.models import AuditEvent
    from app.services.chat_verify import verify_claims

    ctx = _seed_graph(db)
    other = _seed_graph(db)  # 第二个站点
    foreign_identity = other["identities"]["/"].id
    status, claims = verify_claims(
        db,
        [_claim(foreign_identity, value=100)],
        site_id=ctx["site"].id,
        context_fingerprint="fp",
        lpv_snapshot_id=ctx["snapshot"].id,
    )
    assert status == "unverified"
    assert "cross_site_reference" in claims[0]["verify_reasons"]

    audits = list(db.scalars(select(AuditEvent).where(AuditEvent.action == "chat.claim_unverified")))
    assert len(audits) == 1
    assert audits[0].payload["reasons"] == ["cross_site_reference"]


@requires_postgres
def test_incomplete_data_is_blocked(db: Session):
    from app.services.chat_verify import verify_claims

    ctx = _seed_graph(db)
    pricing = ctx["identities"]["/pricing"].id  # status = partial
    status, claims = verify_claims(
        db,
        [_claim(pricing, value=40)],
        site_id=ctx["site"].id,
        context_fingerprint="fp",
        lpv_snapshot_id=ctx["snapshot"].id,
    )
    assert status == "unverified"
    assert "incomplete_data" in claims[0]["verify_reasons"]


@requires_postgres
def test_currency_mismatch_is_blocked(db: Session):
    from app.services.chat_verify import verify_claims

    ctx = _seed_graph(db)
    home = ctx["identities"]["/"].id  # USD
    status, claims = verify_claims(
        db,
        [_claim(home, value=100, unit="EUR")],
        site_id=ctx["site"].id,
        context_fingerprint="fp",
        lpv_snapshot_id=ctx["snapshot"].id,
    )
    assert status == "unverified"
    assert "currency_mismatch" in claims[0]["verify_reasons"]


# --- 证据状态 ---


@requires_postgres
def test_stale_head_blocks_all_claims(db: Session):
    from app.models import SiteValueHead
    from app.services.chat_verify import verify_claims
    from tests.test_evidence_builder import CHANNEL, WINDOW_DAYS

    ctx = _seed_graph(db)
    home = ctx["identities"]["/"].id
    head = db.get(SiteValueHead, (ctx["site"].id, CHANNEL, WINDOW_DAYS))
    head.is_stale = True
    head.stale_reason = "inputs_changed"
    db.flush()

    status, claims = verify_claims(
        db,
        [_claim(home, value=100)],
        site_id=ctx["site"].id,
        context_fingerprint="fp",
        lpv_snapshot_id=ctx["snapshot"].id,
    )
    assert status == "unverified"
    assert "evidence_stale" in claims[0]["verify_reasons"]


@requires_postgres
def test_superseded_snapshot_is_blocked(db: Session):
    """head 指向新快照后，引用旧快照的 claims → snapshot_superseded。"""
    from decimal import Decimal

    from app.models import PageValueRow, PageValueSnapshot, SiteValueHead
    from app.services.chat_verify import verify_claims
    from tests.test_evidence_builder import CHANNEL, WINDOW_DAYS

    ctx = _seed_graph(db)
    home = ctx["identities"]["/"].id

    old_snapshot = ctx["snapshot"]
    new_snapshot = PageValueSnapshot(
        id=uuid.uuid4(),
        site_id=ctx["site"].id,
        channel=CHANNEL,
        window_days=WINDOW_DAYS,
        config_version=ctx["config"].version,
        identity_rules_version=ctx["rules"].version,
        normalization_algorithm_version="norm-v1",
        url_relation_version=ctx["relation"].version,
        calculation_version="lpv-v1",
        ga4_binding_id=ctx["binding"].id,
        ga4_binding_version=ctx["binding"].binding_version,
        input_manifest={"seed": True, "new": True},
        input_fingerprint="lpv-new-fp",
        snapshot_hash="lpv-new-hash",
    )
    db.add(new_snapshot)
    db.flush()
    db.add(
        PageValueRow(
            snapshot_id=new_snapshot.id,
            url_identity_id=home,
            canonical_url="https://www.example.com/",
            landing_page_realized_value=Decimal("100.0000"),
            landing_page_realized_value_status="known",
            data_completeness={"seed": True},
            is_rankable=True,
            value_currency="USD",
            reasons=[],
        )
    )
    head = db.get(SiteValueHead, (ctx["site"].id, CHANNEL, WINDOW_DAYS))
    head.current_snapshot_id = new_snapshot.id
    db.flush()

    status, claims = verify_claims(
        db,
        [_claim(home, value=100)],
        site_id=ctx["site"].id,
        context_fingerprint="fp",
        lpv_snapshot_id=old_snapshot.id,
    )
    assert status == "unverified"
    assert "snapshot_superseded" in claims[0]["verify_reasons"]


@requires_postgres
def test_missing_or_malformed_refs_are_unverified(db: Session):
    from app.services.chat_verify import verify_claims

    ctx = _seed_graph(db)
    claims_payload = [
        {"claim": "无引用", "value": None, "unit": None, "evidence_refs": []},
        {
            "claim": "坏引用",
            "value": None,
            "unit": None,
            "evidence_refs": [
                {"source": "gsc_raw", "table": "gsc_page_daily", "row_ref": "x", "metric": "clicks"}
            ],
        },
        {"claim": "不存在", "value": None, "unit": None,
         "evidence_refs": [_ref(uuid.uuid4())]},
    ]
    status, claims = verify_claims(
        db,
        claims_payload,
        site_id=ctx["site"].id,
        context_fingerprint="fp",
        lpv_snapshot_id=ctx["snapshot"].id,
    )
    assert status == "unverified"
    assert claims[0]["verify_reasons"] == ["evidence_missing"]
    assert "evidence_source_unverifiable" in claims[1]["verify_reasons"]
    assert "evidence_not_found" in claims[2]["verify_reasons"]


@requires_postgres
def test_partial_status_when_mixed(db: Session):
    from app.services.chat_verify import verify_claims

    ctx = _seed_graph(db)
    home = ctx["identities"]["/"].id
    status, claims = verify_claims(
        db,
        [
            _claim(home, value=100),          # verified
            _claim(uuid.uuid4(), value=100),  # not found → unverified
        ],
        site_id=ctx["site"].id,
        context_fingerprint="fp",
        lpv_snapshot_id=ctx["snapshot"].id,
    )
    assert status == "partial"
    assert [c["verify"] for c in claims] == ["verified", "unverified"]


@requires_postgres
def test_percentage_unit_not_recomputable_is_unverified(db: Session):
    from app.services.chat_verify import verify_claims

    ctx = _seed_graph(db)
    home = ctx["identities"]["/"].id
    status, claims = verify_claims(
        db,
        [_claim(home, value=-35, unit="%")],
        site_id=ctx["site"].id,
        context_fingerprint="fp",
        lpv_snapshot_id=ctx["snapshot"].id,
    )
    assert status == "unverified"
    assert "not_recomputable" in claims[0]["verify_reasons"]
