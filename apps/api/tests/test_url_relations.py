"""URL relations conflicts + immutable relation versions (Task 6)."""

from __future__ import annotations

import os
import uuid

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from tests.postgres_support import DATABASE_URL, POSTGRES_SKIP_REASON, postgres_available

requires_postgres = pytest.mark.skipif(
    not postgres_available(),
    reason=POSTGRES_SKIP_REASON,
)

DEFAULT_RULES = {
    "preferred_host": "www.example.com",
    "strip_params": ["utm_source", "utm_medium", "utm_campaign"],
    "trailing_slash": "strip",
}


# --- Pure detect_conflicts ---


def test_detect_conflicts_canonical_redirect_mismatch():
    from app.services.url_relations import RelationEdge, detect_conflicts

    a, b, c = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    edges = [
        RelationEdge(from_id=a, to_id=b, relation_type="canonical"),
        RelationEdge(from_id=a, to_id=c, relation_type="redirect"),
    ]
    conflicts = detect_conflicts(edges)
    codes = {c.code for c in conflicts}
    assert "canonical_redirect_mismatch" in codes


def test_detect_conflicts_cycle():
    from app.services.url_relations import RelationEdge, detect_conflicts

    a, b, c = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    edges = [
        RelationEdge(from_id=a, to_id=b, relation_type="redirect"),
        RelationEdge(from_id=b, to_id=c, relation_type="redirect"),
        RelationEdge(from_id=c, to_id=a, relation_type="canonical"),
    ]
    conflicts = detect_conflicts(edges)
    codes = {c.code for c in conflicts}
    assert "cycle" in codes


def test_detect_conflicts_self_reference_is_uninformative():
    from app.services.url_relations import RelationEdge, detect_conflicts

    a = uuid.uuid4()
    edges = [RelationEdge(from_id=a, to_id=a, relation_type="canonical")]
    conflicts = detect_conflicts(edges)
    codes = {c.code for c in conflicts}
    assert "self_reference" in codes


def test_detect_conflicts_clean_chain_no_conflict():
    from app.services.url_relations import RelationEdge, detect_conflicts

    a, b, c = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    edges = [
        RelationEdge(from_id=a, to_id=b, relation_type="redirect"),
        RelationEdge(from_id=b, to_id=c, relation_type="canonical"),
    ]
    conflicts = detect_conflicts(edges)
    assert conflicts == []


# --- DB fixtures ---


@pytest.fixture(scope="module")
def relations_db_engine():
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
def db(relations_db_engine) -> Session:
    from app.config import get_settings
    from app.db import reset_db_state
    from app.models import Site

    get_settings.cache_clear()
    reset_db_state()

    factory = sessionmaker(bind=relations_db_engine, autoflush=False, autocommit=False)
    session = factory()
    session.begin()
    site = Site(
        id=uuid.uuid4(),
        name="Example",
        domain=f"ex-{uuid.uuid4().hex[:8]}.com",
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


def _seed_identities(db: Session, site_id: uuid.UUID, n: int = 3):
    from app.services.url_identity import (
        create_or_advance_identity_rules,
        upsert_identity,
    )

    rules = create_or_advance_identity_rules(
        db, site_id=site_id, rules=DEFAULT_RULES, algorithm_version="norm-v1"
    )
    ids = []
    for i in range(n):
        row = upsert_identity(
            db,
            site_id=site_id,
            identity_rules_version=rules.version,
            raw_url=f"https://example.com/p{i}",
            rules=rules.rules_json,
            algorithm_version=rules.normalization_algorithm_version,
        )
        ids.append(row)
    return rules, ids


# --- Integration ---


@requires_postgres
def test_recompute_conflicts_marks_mismatch_edges(db: Session):
    from app.models import UrlRelation
    from app.services.url_relations import recompute_conflicts, upsert_relation

    site = db.info["site"]
    _, (a, b, c) = _seed_identities(db, site.id, 3)

    upsert_relation(
        db,
        site_id=site.id,
        from_identity_id=a.id,
        to_identity_id=b.id,
        relation_type="canonical",
    )
    upsert_relation(
        db,
        site_id=site.id,
        from_identity_id=a.id,
        to_identity_id=c.id,
        relation_type="redirect",
    )

    conflicts = recompute_conflicts(db, site_id=site.id)
    assert any(c.code == "canonical_redirect_mismatch" for c in conflicts)

    rows = db.scalars(
        select(UrlRelation).where(UrlRelation.site_id == site.id)
    ).all()
    assert all(r.status == "conflict" for r in rows)


@requires_postgres
def test_recompute_conflicts_marks_cycle(db: Session):
    from app.models import UrlRelation
    from app.services.url_relations import recompute_conflicts, upsert_relation

    site = db.info["site"]
    _, (a, b, c) = _seed_identities(db, site.id, 3)

    upsert_relation(
        db,
        site_id=site.id,
        from_identity_id=a.id,
        to_identity_id=b.id,
        relation_type="redirect",
    )
    upsert_relation(
        db,
        site_id=site.id,
        from_identity_id=b.id,
        to_identity_id=c.id,
        relation_type="redirect",
    )
    upsert_relation(
        db,
        site_id=site.id,
        from_identity_id=c.id,
        to_identity_id=a.id,
        relation_type="canonical",
    )

    conflicts = recompute_conflicts(db, site_id=site.id)
    assert any(c.code == "cycle" for c in conflicts)

    statuses = {
        r.status
        for r in db.scalars(select(UrlRelation).where(UrlRelation.site_id == site.id))
    }
    assert statuses == {"conflict"}


@requires_postgres
def test_historical_relation_version_separate_from_current_graph(db: Session):
    from app.models import UrlRelation, UrlRelationVersion
    from app.services.url_relations import (
        commit_relation_version,
        load_relation_version,
        upsert_relation,
    )

    site = db.info["site"]
    _, (a, b, c) = _seed_identities(db, site.id, 3)

    upsert_relation(
        db,
        site_id=site.id,
        from_identity_id=a.id,
        to_identity_id=b.id,
        relation_type="canonical",
    )
    v1 = commit_relation_version(db, site_id=site.id)
    assert v1.version == 1
    assert v1.graph_hash

    # Mutate current graph after snapshot
    upsert_relation(
        db,
        site_id=site.id,
        from_identity_id=a.id,
        to_identity_id=c.id,
        relation_type="redirect",
    )
    v2 = commit_relation_version(db, site_id=site.id)
    assert v2.version == 2

    historical = load_relation_version(db, site_id=site.id, version=1)
    assert len(historical["edges"]) == 1
    assert historical["edges"][0]["to_identity_id"] == str(b.id)

    current = db.scalars(
        select(UrlRelation).where(UrlRelation.site_id == site.id)
    ).all()
    assert len(current) == 2

    # Old version row unchanged
    pinned = db.scalar(
        select(UrlRelationVersion).where(
            UrlRelationVersion.site_id == site.id,
            UrlRelationVersion.version == 1,
        )
    )
    assert pinned is not None
    assert pinned.graph_json == historical
    assert pinned.graph_hash == v1.graph_hash


@requires_postgres
def test_url_relation_versions_immutable_against_update_delete(db: Session):
    from app.models import UrlRelationVersion
    from app.services.url_relations import commit_relation_version, upsert_relation

    site = db.info["site"]
    _, (a, b) = _seed_identities(db, site.id, 2)
    upsert_relation(
        db,
        site_id=site.id,
        from_identity_id=a.id,
        to_identity_id=b.id,
        relation_type="canonical",
    )
    v1 = commit_relation_version(db, site_id=site.id)

    with pytest.raises(DBAPIError):
        with db.begin_nested():
            db.execute(
                text(
                    "UPDATE url_relation_versions SET graph_hash = 'tampered' WHERE id = :id"
                ),
                {"id": v1.id},
            )
            db.flush()

    with pytest.raises(DBAPIError):
        with db.begin_nested():
            db.execute(
                text("DELETE FROM url_relation_versions WHERE id = :id"),
                {"id": v1.id},
            )
            db.flush()

    still = db.get(UrlRelationVersion, v1.id)
    assert still is not None
    assert still.graph_hash == v1.graph_hash


@requires_postgres
def test_identity_rule_versions_immutable_against_update_delete(db: Session):
    from app.models import IdentityRuleVersion
    from app.services.url_identity import create_or_advance_identity_rules

    site = db.info["site"]
    v1 = create_or_advance_identity_rules(
        db, site_id=site.id, rules=DEFAULT_RULES, algorithm_version="norm-v1"
    )

    with pytest.raises(DBAPIError):
        with db.begin_nested():
            db.execute(
                text(
                    "UPDATE identity_rule_versions SET rules_hash = 'tampered' WHERE id = :id"
                ),
                {"id": v1.id},
            )
            db.flush()

    with pytest.raises(DBAPIError):
        with db.begin_nested():
            db.execute(
                text("DELETE FROM identity_rule_versions WHERE id = :id"),
                {"id": v1.id},
            )
            db.flush()

    still = db.get(IdentityRuleVersion, v1.id)
    assert still is not None
    assert still.rules_hash == v1.rules_hash


@requires_postgres
def test_commit_relation_version_increments_under_site_lock(db: Session):
    """Concurrent-safe versioning: successive commits get 1 then 2."""
    from app.services.url_relations import commit_relation_version, upsert_relation

    site = db.info["site"]
    _, (a, b) = _seed_identities(db, site.id, 2)
    upsert_relation(
        db,
        site_id=site.id,
        from_identity_id=a.id,
        to_identity_id=b.id,
        relation_type="canonical",
    )
    v1 = commit_relation_version(db, site_id=site.id)
    v2 = commit_relation_version(db, site_id=site.id)
    assert (v1.version, v2.version) == (1, 2)
