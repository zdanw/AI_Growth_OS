"""URL Identity (Task 5): normalize_url + upsert_identity + rule versions."""

from __future__ import annotations

import os
import uuid

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session, sessionmaker

from tests.postgres_support import DATABASE_URL, POSTGRES_SKIP_REASON, postgres_available

requires_postgres = pytest.mark.skipif(
    not postgres_available(),
    reason=POSTGRES_SKIP_REASON,
)

DEFAULT_RULES = {
    "preferred_host": "www.example.com",
    "strip_params": [
        "utm_source",
        "utm_medium",
        "utm_campaign",
        "utm_term",
        "utm_content",
        "gclid",
        "fbclid",
    ],
    "trailing_slash": "strip",
}


# --- Pure function tests (no DB) ---


def test_normalize_strips_utm_and_rewrites_host():
    from app.services.url_identity import normalize_url

    raw = "https://Example.com/Path/Page/?utm_source=google&utm_medium=cpc&id=42"
    out = normalize_url(raw, DEFAULT_RULES, "norm-v1")
    assert out == "https://www.example.com/Path/Page?id=42"


def test_normalize_strips_trailing_slash_except_root():
    from app.services.url_identity import normalize_url

    assert (
        normalize_url("https://www.example.com/a/b/", DEFAULT_RULES, "norm-v1")
        == "https://www.example.com/a/b"
    )
    assert (
        normalize_url("https://www.example.com/", DEFAULT_RULES, "norm-v1")
        == "https://www.example.com/"
    )


def test_normalize_unknown_algorithm_version_raises():
    from app.services.url_identity import UnknownAlgorithmVersion, normalize_url

    with pytest.raises(UnknownAlgorithmVersion):
        normalize_url("https://www.example.com/", DEFAULT_RULES, "norm-v999")


V2_RULES = {
    **DEFAULT_RULES,
    "preferred_host": "bebcare.com",
    "collapse_paths": ["/checkouts/", "/orders/", "/account/orders/"],
}


def test_normalize_v2_collapses_token_paths_to_prefix():
    from app.services.url_identity import normalize_url

    out = normalize_url(
        "https://bebcare.com/checkouts/cn/hWNJIztACmgTKtcCbhFtX1wm/en-us",
        V2_RULES,
        "norm-v2",
    )
    assert out == "https://bebcare.com/checkouts"


def test_normalize_v2_collapses_all_token_variants_to_same_identity():
    from app.services.url_identity import normalize_url

    a = normalize_url(
        "https://bebcare.com/orders/e4b0e6889c31a16347d2508f7f12", V2_RULES, "norm-v2"
    )
    b = normalize_url(
        "https://bebcare.com/account/orders/6df13438432ead2f", V2_RULES, "norm-v2"
    )
    assert a == "https://bebcare.com/orders"
    assert b == "https://bebcare.com/account/orders"


def test_normalize_v2_does_not_overmatch_prefix():
    from app.services.url_identity import normalize_url

    out = normalize_url(
        "https://bebcare.com/checkouts-xyz/page", V2_RULES, "norm-v2"
    )
    assert out == "https://bebcare.com/checkouts-xyz/page"


def test_normalize_v2_keeps_non_matching_paths_v1_semantics():
    from app.services.url_identity import normalize_url

    out = normalize_url(
        "https://Example.com/products/mat/?utm_source=google",
        V2_RULES,
        "norm-v2",
    )
    assert out == "https://bebcare.com/products/mat"


def test_normalize_v2_without_collapse_rules_equals_v1():
    from app.services.url_identity import normalize_url

    rules = {"preferred_host": "bebcare.com", "trailing_slash": "strip"}
    raw = "https://Example.com/p/?utm_source=a"
    assert normalize_url(raw, rules, "norm-v2") == normalize_url(raw, rules, "norm-v1")


def test_normalize_dispatches_by_algorithm_version_not_latest_default():
    """Pinned old algorithm must keep its behavior; new code must not silent-replace."""
    from app.services import url_identity as mod

    calls: list[str] = []

    def _v1(url: str, rules: dict) -> str:
        calls.append("v1")
        return "v1-result"

    def _v2(url: str, rules: dict) -> str:
        calls.append("v2")
        return "v2-result"

    original = dict(mod.ALGORITHM_REGISTRY)
    try:
        mod.ALGORITHM_REGISTRY.clear()
        mod.ALGORITHM_REGISTRY["norm-v1"] = _v1
        mod.ALGORITHM_REGISTRY["norm-v2"] = _v2

        assert mod.normalize_url("https://x/", {}, "norm-v1") == "v1-result"
        assert mod.normalize_url("https://x/", {}, "norm-v2") == "v2-result"
        assert calls == ["v1", "v2"]
    finally:
        mod.ALGORITHM_REGISTRY.clear()
        mod.ALGORITHM_REGISTRY.update(original)


# --- DB tests ---


@pytest.fixture(scope="module")
def identity_db_engine():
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
def db(identity_db_engine) -> Session:
    from app.config import get_settings
    from app.db import reset_db_state
    from app.models import Site

    get_settings.cache_clear()
    reset_db_state()

    factory = sessionmaker(bind=identity_db_engine, autoflush=False, autocommit=False)
    session = factory()
    # Isolate each test in a nested transaction
    session.begin()
    site = Site(
        id=uuid.uuid4(),
        name="Example",
        domain="example.com",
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


@requires_postgres
def test_ensure_default_identity_rules_seeds_once(db: Session):
    from app.services.url_identity import ensure_default_identity_rules

    site = db.info["site"]
    v1 = ensure_default_identity_rules(db, site_id=site.id)
    assert v1.version == 1
    assert v1.rules_json["preferred_host"] == "example.com"
    assert v1.normalization_algorithm_version == "norm-v1"

    again = ensure_default_identity_rules(db, site_id=site.id)
    assert again.id == v1.id
    assert again.version == 1


@requires_postgres
def test_create_and_advance_identity_rule_versions(db: Session):
    from app.models import IdentityRuleVersion
    from app.services.url_identity import create_or_advance_identity_rules

    site = db.info["site"]
    v1 = create_or_advance_identity_rules(
        db, site_id=site.id, rules=DEFAULT_RULES, algorithm_version="norm-v1"
    )
    assert v1.version == 1
    assert v1.normalization_algorithm_version == "norm-v1"
    assert v1.rules_json == DEFAULT_RULES
    assert v1.rules_hash

    changed = {**DEFAULT_RULES, "preferred_host": "example.com"}
    v2 = create_or_advance_identity_rules(
        db, site_id=site.id, rules=changed, algorithm_version="norm-v1"
    )
    assert v2.version == 2
    assert v2.rules_json["preferred_host"] == "example.com"

    # Old row untouched
    row1 = db.get(IdentityRuleVersion, v1.id)
    assert row1 is not None
    assert row1.rules_json == DEFAULT_RULES
    assert row1.version == 1

    rows = db.scalars(
        select(IdentityRuleVersion).where(IdentityRuleVersion.site_id == site.id)
    ).all()
    assert len(rows) == 2


@requires_postgres
def test_upsert_identity_preserves_raw_and_dedupes_normalized(db: Session):
    from app.models import UrlIdentity
    from app.services.url_identity import (
        create_or_advance_identity_rules,
        upsert_identity,
    )

    site = db.info["site"]
    rules = create_or_advance_identity_rules(
        db, site_id=site.id, rules=DEFAULT_RULES, algorithm_version="norm-v1"
    )

    raw_a = "https://Example.com/page?utm_source=ads&id=1"
    raw_b = "https://www.example.com/page?id=1&utm_campaign=spring"

    id_a = upsert_identity(
        db,
        site_id=site.id,
        identity_rules_version=rules.version,
        raw_url=raw_a,
        rules=rules.rules_json,
        algorithm_version=rules.normalization_algorithm_version,
    )
    id_b = upsert_identity(
        db,
        site_id=site.id,
        identity_rules_version=rules.version,
        raw_url=raw_b,
        rules=rules.rules_json,
        algorithm_version=rules.normalization_algorithm_version,
    )

    assert id_a.id == id_b.id
    assert id_a.normalized_url == "https://www.example.com/page?id=1"
    # raw is caller-owned; identity row never stores/overwrites raw
    assert not hasattr(id_a, "raw_url") or getattr(id_a, "raw_url", None) is None

    all_rows = db.scalars(
        select(UrlIdentity).where(UrlIdentity.site_id == site.id)
    ).all()
    assert len(all_rows) == 1


@requires_postgres
def test_rule_upgrade_keeps_old_identity_rows(db: Session):
    from app.models import UrlIdentity
    from app.services.url_identity import (
        create_or_advance_identity_rules,
        upsert_identity,
    )

    site = db.info["site"]
    v1 = create_or_advance_identity_rules(
        db, site_id=site.id, rules=DEFAULT_RULES, algorithm_version="norm-v1"
    )
    old = upsert_identity(
        db,
        site_id=site.id,
        identity_rules_version=v1.version,
        raw_url="https://example.com/x?utm_source=a",
        rules=v1.rules_json,
        algorithm_version=v1.normalization_algorithm_version,
    )
    old_id = old.id
    old_norm = old.normalized_url

    v2_rules = {**DEFAULT_RULES, "preferred_host": "m.example.com"}
    v2 = create_or_advance_identity_rules(
        db, site_id=site.id, rules=v2_rules, algorithm_version="norm-v1"
    )
    new = upsert_identity(
        db,
        site_id=site.id,
        identity_rules_version=v2.version,
        raw_url="https://example.com/x?utm_source=a",
        rules=v2.rules_json,
        algorithm_version=v2.normalization_algorithm_version,
    )

    assert new.id != old_id
    assert new.identity_rules_version == 2
    assert new.normalized_url == "https://m.example.com/x"

    # Old identity row not silently rewritten
    refreshed = db.get(UrlIdentity, old_id)
    assert refreshed is not None
    assert refreshed.normalized_url == old_norm
    assert refreshed.identity_rules_version == 1
