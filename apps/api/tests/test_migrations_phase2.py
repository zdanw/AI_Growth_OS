"""Phase-2 migration acceptance (Task 3): 8 tables + triggers, no tombstones.

Requires Postgres. Prefer TEST_DATABASE_URL (T2 used port 5433).
"""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta, timezone

# Reuse T2 test DB when unset (seo-test-pg on 5433) — before postgres_support bind.
if "TEST_DATABASE_URL" not in os.environ:
    os.environ["TEST_DATABASE_URL"] = (
        "postgresql+psycopg://postgres:postgres@127.0.0.1:5433/website_intelligence_test"
    )

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from tests.postgres_support import (
    DATABASE_URL,
    POSTGRES_SKIP_REASON,
    postgres_available,
)

PHASE2_TABLES = (
    "llm_usage_events",
    "llm_reservations",
    "diagnosis_rule_config_versions",
    "diagnosis_runs",
    "diagnosis_findings",
    "chat_sessions",
    "chat_messages",
    "agent_tasks",
)

PHASE2_TRIGGERS = (
    ("llm_usage_events", "trg_llm_usage_append_only"),
    ("diagnosis_rule_config_versions", "trg_rule_config_publish_switch"),
    ("diagnosis_runs", "trg_runs_snapshot_write_once"),
    ("agent_tasks", "trg_agent_tasks_combo"),
    ("diagnosis_findings", "trg_findings_immutable"),
    ("llm_reservations", "trg_llm_reservation_state"),
)

requires_postgres = pytest.mark.skipif(
    not postgres_available(),
    reason=POSTGRES_SKIP_REASON,
)


@pytest.fixture(scope="module")
def engine():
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
def db(engine) -> Session:
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = factory()
    try:
        yield session
        session.rollback()
    finally:
        session.close()


def _site(db: Session):
    from app.models import Site

    site = Site(
        id=uuid.uuid4(),
        name="P2",
        domain=f"p2-{uuid.uuid4().hex[:8]}.com",
        timezone="Asia/Shanghai",
        currency="USD",
    )
    db.add(site)
    db.flush()
    return site


def _user(db: Session):
    from app.models import User

    user = User(
        id=uuid.uuid4(),
        email=f"u-{uuid.uuid4().hex[:8]}@example.com",
        password_hash="x",
    )
    db.add(user)
    db.flush()
    return user


def _rule_config(db: Session, site, *, version: int = 1, status: str = "draft"):
    from app.models import DiagnosisRuleConfigVersion

    row = DiagnosisRuleConfigVersion(
        id=uuid.uuid4(),
        site_id=site.id,
        version=version,
        config_json={"rules": []},
        config_hash="cfg-hash",
        status=status,
        published_at=datetime.now(timezone.utc) if status == "published" else None,
    )
    db.add(row)
    db.flush()
    return row


def _run(db: Session, site, config, *, status: str = "queued"):
    from app.models import DiagnosisRun

    row = DiagnosisRun(
        id=uuid.uuid4(),
        site_id=site.id,
        status=status,
        triggered_by="manual",
        config_version_id=config.id,
        ruleset_version="ruleset-1.0.0",
        payload_version=1,
    )
    db.add(row)
    db.flush()
    return row


def _finding(db: Session, site, run, config, *, status: str = "open"):
    from app.models import DiagnosisFinding

    row = DiagnosisFinding(
        id=uuid.uuid4(),
        run_id=run.id,
        site_id=site.id,
        finding_identity_hash=f"h-{uuid.uuid4().hex}",
        rule_id="R1.1",
        causal_layer=1,
        severity="medium",
        title="t",
        detail="d",
        evidence={"k": 1},
        status=status,
        rule_config_version_id=config.id,
        ruleset_version="ruleset-1.0.0",
        blocked_reason="gate" if status == "blocked" else None,
    )
    db.add(row)
    db.flush()
    return row


@requires_postgres
def test_empty_upgrade_creates_phase2_tables_only(engine):
    insp = inspect(engine)
    names = set(insp.get_table_names())
    for table in PHASE2_TABLES:
        assert table in names, f"missing table {table}"
    assert "llm_reservation_tombstones" not in names


@requires_postgres
def test_llm_reservations_uk_and_redis_synced_column(engine, db: Session):
    site = _site(db)
    cols = {c["name"] for c in inspect(engine).get_columns("llm_reservations")}
    assert "redis_synced" in cols

    lid = uuid.uuid4()
    db.execute(
        text(
            """
            INSERT INTO llm_reservations
              (id, site_id, purpose, logical_request_id, fingerprint, quota_bucket,
               state, attempt_count, redis_synced)
            VALUES
              (:id, :site_id, 'chat', :lid, 'fp', '20261209', 'reserved', 0, false)
            """
        ),
        {"id": uuid.uuid4(), "site_id": site.id, "lid": lid},
    )
    db.flush()
    with pytest.raises(IntegrityError):
        db.execute(
            text(
                """
                INSERT INTO llm_reservations
                  (id, site_id, purpose, logical_request_id, fingerprint, quota_bucket,
                   state, attempt_count, redis_synced)
                VALUES
                  (:id, :site_id, 'chat', :lid, 'fp2', '20261209', 'reserved', 0, false)
                """
            ),
            {"id": uuid.uuid4(), "site_id": site.id, "lid": lid},
        )
        db.flush()
    db.rollback()


@requires_postgres
def test_phase2_triggers_exist(engine):
    with engine.connect() as conn:
        for table, trg in PHASE2_TRIGGERS:
            n = conn.execute(
                text(
                    """
                    SELECT COUNT(*) FROM pg_trigger t
                    JOIN pg_class c ON c.oid = t.tgrelid
                    JOIN pg_namespace n ON n.oid = c.relnamespace
                    WHERE n.nspname = 'public' AND c.relname = :table
                      AND t.tgname = :trg AND NOT t.tgisinternal
                    """
                ),
                {"table": table, "trg": trg},
            ).scalar_one()
            assert n >= 1, f"missing trigger {trg} on {table}"


@requires_postgres
def test_llm_usage_append_only(db: Session):
    site = _site(db)
    eid = uuid.uuid4()
    db.execute(
        text(
            """
            INSERT INTO llm_usage_events
              (id, site_id, purpose, logical_request_id, provider_attempt_id,
               attempt_no, model, pricing_version, status)
            VALUES
              (:id, :site_id, 'chat', :lid, :paid, 1, 'deepseek-chat', 'v1', 'ok')
            """
        ),
        {
            "id": eid,
            "site_id": site.id,
            "lid": uuid.uuid4(),
            "paid": uuid.uuid4(),
        },
    )
    db.flush()
    with pytest.raises(DBAPIError):
        db.execute(
            text("UPDATE llm_usage_events SET status='failed' WHERE id=:id"),
            {"id": eid},
        )
        db.flush()
    db.rollback()

    site = _site(db)
    eid = uuid.uuid4()
    db.execute(
        text(
            """
            INSERT INTO llm_usage_events
              (id, site_id, purpose, logical_request_id, provider_attempt_id,
               attempt_no, model, pricing_version, status)
            VALUES
              (:id, :site_id, 'chat', :lid, :paid, 1, 'deepseek-chat', 'v1', 'ok')
            """
        ),
        {
            "id": eid,
            "site_id": site.id,
            "lid": uuid.uuid4(),
            "paid": uuid.uuid4(),
        },
    )
    db.flush()
    with pytest.raises(DBAPIError):
        db.execute(text("DELETE FROM llm_usage_events WHERE id=:id"), {"id": eid})
        db.flush()
    db.rollback()


@requires_postgres
def test_runs_snapshot_write_once(db: Session):
    site = _site(db)
    cfg = _rule_config(db, site, status="published")
    run = _run(db, site, cfg)
    db.execute(
        text(
            "UPDATE diagnosis_runs SET evidence_snapshot_json=:j WHERE id=:id"
        ),
        {"j": '{"a":1}', "id": run.id},
    )
    db.flush()
    with pytest.raises(DBAPIError):
        db.execute(
            text(
                "UPDATE diagnosis_runs SET evidence_snapshot_json=:j WHERE id=:id"
            ),
            {"j": '{"a":2}', "id": run.id},
        )
        db.flush()
    db.rollback()

    site = _site(db)
    cfg = _rule_config(db, site, status="published")
    run = _run(db, site, cfg)
    db.execute(
        text(
            "UPDATE diagnosis_runs SET evidence_snapshot_json=:j WHERE id=:id"
        ),
        {"j": '{"a":1}', "id": run.id},
    )
    db.flush()
    with pytest.raises(DBAPIError):
        db.execute(
            text(
                "UPDATE diagnosis_runs SET evidence_snapshot_json=NULL WHERE id=:id"
            ),
            {"id": run.id},
        )
        db.flush()
    db.rollback()


@requires_postgres
def test_agent_tasks_combo_check(db: Session):
    site = _site(db)
    cfg = _rule_config(db, site, status="published")
    run = _run(db, site, cfg, status="complete")
    finding = _finding(db, site, run, cfg)

    with pytest.raises(IntegrityError):
        db.execute(
            text(
                """
                INSERT INTO agent_tasks
                  (id, finding_id, site_id, task_type, title, brief_json,
                   generation_status, status)
                VALUES
                  (:id, :fid, :site_id, 'suggestion_brief', 't', '{}'::jsonb,
                   'pending', 'proposed')
                """
            ),
            {"id": uuid.uuid4(), "fid": finding.id, "site_id": site.id},
        )
        db.flush()
    db.rollback()


@requires_postgres
def test_llm_reservation_state_machine(db: Session):
    site = _site(db)
    rid = uuid.uuid4()
    lid = uuid.uuid4()
    db.execute(
        text(
            """
            INSERT INTO llm_reservations
              (id, site_id, purpose, logical_request_id, fingerprint, quota_bucket,
               state, attempt_count, redis_synced)
            VALUES
              (:id, :site_id, 'chat', :lid, 'fp', '20261209', 'reserved', 0, false)
            """
        ),
        {"id": rid, "site_id": site.id, "lid": lid},
    )
    db.flush()

    # illegal jump reserved → succeeded
    with pytest.raises(DBAPIError):
        db.execute(
            text(
                """
                UPDATE llm_reservations
                SET state='succeeded', terminal_at=now(), updated_at=now()
                WHERE id=:id
                """
            ),
            {"id": rid},
        )
        db.flush()
    db.rollback()

    site = _site(db)
    rid = uuid.uuid4()
    lid = uuid.uuid4()
    db.execute(
        text(
            """
            INSERT INTO llm_reservations
              (id, site_id, purpose, logical_request_id, fingerprint, quota_bucket,
               state, attempt_count, redis_synced, terminal_at)
            VALUES
              (:id, :site_id, 'chat', :lid, 'fp', '20261209', 'succeeded', 1, true, now())
            """
        ),
        {"id": rid, "site_id": site.id, "lid": lid},
    )
    db.flush()
    # terminal delete before 365d forbidden
    with pytest.raises(DBAPIError):
        db.execute(text("DELETE FROM llm_reservations WHERE id=:id"), {"id": rid})
        db.flush()
    db.rollback()

    # aged terminal row may be deleted
    site = _site(db)
    rid = uuid.uuid4()
    lid = uuid.uuid4()
    old = datetime.now(timezone.utc) - timedelta(days=366)
    db.execute(
        text(
            """
            INSERT INTO llm_reservations
              (id, site_id, purpose, logical_request_id, fingerprint, quota_bucket,
               state, attempt_count, redis_synced, terminal_at, created_at, updated_at)
            VALUES
              (:id, :site_id, 'chat', :lid, 'fp', '20261209', 'failed', 0, false,
               :old, :old, :old)
            """
        ),
        {"id": rid, "site_id": site.id, "lid": lid, "old": old},
    )
    db.flush()
    db.execute(text("DELETE FROM llm_reservations WHERE id=:id"), {"id": rid})
    db.flush()
    db.rollback()


@requires_postgres
def test_no_tombstones_table(engine):
    assert "llm_reservation_tombstones" not in inspect(engine).get_table_names()


# --- Full-table inventory (dictionary column / UK / FK diff) ---

REQUIRED_COLUMNS: dict[str, set[str]] = {
    "llm_usage_events": {
        "id",
        "site_id",
        "purpose",
        "logical_request_id",
        "provider_attempt_id",
        "attempt_no",
        "model",
        "prompt_tokens",
        "completion_tokens",
        "total_tokens",
        "cost",
        "currency",
        "pricing_version",
        "prompt_version",
        "duration_ms",
        "status",
        "error_code",
        "created_at",
    },
    "llm_reservations": {
        "id",
        "site_id",
        "purpose",
        "logical_request_id",
        "fingerprint",
        "quota_bucket",
        "state",
        "attempt_count",
        "result_ref",
        "error_code",
        "created_at",
        "updated_at",
        "terminal_at",
        "redis_synced",
    },
    "diagnosis_rule_config_versions": {
        "id",
        "site_id",
        "version",
        "config_json",
        "config_hash",
        "status",
        "created_by",
        "created_at",
        "published_at",
    },
    "diagnosis_runs": {
        "id",
        "site_id",
        "status",
        "triggered_by",
        "created_by",
        "evidence_snapshot_json",
        "input_fingerprint",
        "page_value_snapshot_id",
        "config_version_id",
        "ruleset_version",
        "payload_version",
        "lease_owner",
        "lease_token",
        "lease_until",
        "attempt_count",
        "max_attempts",
        "next_attempt_at",
        "last_error",
        "started_at",
        "completed_at",
        "created_at",
    },
    "diagnosis_findings": {
        "id",
        "run_id",
        "site_id",
        "finding_identity_hash",
        "rule_id",
        "causal_layer",
        "severity",
        "title",
        "detail",
        "evidence",
        "status",
        "blocked_reason",
        "rule_config_version_id",
        "ruleset_version",
        "rule_disabled",
        "superseded_by_run_id",
        "created_at",
    },
    "chat_sessions": {
        "id",
        "site_id",
        "user_id",
        "title",
        "created_at",
        "last_message_at",
    },
    "chat_messages": {
        "id",
        "session_id",
        "site_id",
        "seq",
        "role",
        "content",
        "claims_json",
        "citations",
        "verify_status",
        "context_fingerprint",
        "client_request_id",
        "logical_request_id",
        "created_at",
    },
    "agent_tasks": {
        "id",
        "finding_id",
        "source_kind",
        "seo_finding_id",
        "geo_finding_id",
        "site_id",
        "task_type",
        "title",
        "brief_json",
        "generation_status",
        "generation_error",
        "generation_attempts",
        "status",
        "approved_by",
        "approved_at",
        "dismissed_reason",
        "blocked_reason",
        "completed_at",
        "reopened_by",
        "reopened_at",
        "created_at",
    },
}


def _unique_col_sets(engine, table: str) -> set[frozenset[str]]:
    insp = inspect(engine)
    out: set[frozenset[str]] = set()
    for uk in insp.get_unique_constraints(table):
        out.add(frozenset(uk["column_names"]))
    for ix in insp.get_indexes(table):
        if ix.get("unique"):
            out.add(frozenset(ix["column_names"]))
    # PK is also uniqueness
    pk = insp.get_pk_constraint(table)
    if pk and pk.get("constrained_columns"):
        out.add(frozenset(pk["constrained_columns"]))
    return out


def _fk_by_name(engine, table: str) -> dict[str, dict]:
    return {fk["name"]: fk for fk in inspect(engine).get_foreign_keys(table)}


@requires_postgres
def test_phase2_full_table_column_inventory(engine):
    insp = inspect(engine)
    assert "llm_reservation_tombstones" not in insp.get_table_names()
    for table, required in REQUIRED_COLUMNS.items():
        have = {c["name"] for c in insp.get_columns(table)}
        missing = required - have
        assert not missing, f"{table} missing columns: {sorted(missing)}"


@requires_postgres
def test_phase2_critical_uks_and_fks(engine):
    # UKs / partial uniques
    assert frozenset({"provider_attempt_id"}) in _unique_col_sets(
        engine, "llm_usage_events"
    )
    assert frozenset({"site_id", "purpose", "logical_request_id"}) in _unique_col_sets(
        engine, "llm_reservations"
    )
    assert frozenset({"site_id", "version"}) in _unique_col_sets(
        engine, "diagnosis_rule_config_versions"
    )
    assert frozenset({"site_id", "id"}) in _unique_col_sets(
        engine, "diagnosis_rule_config_versions"
    )
    assert frozenset({"site_id", "id"}) in _unique_col_sets(engine, "diagnosis_runs")
    assert frozenset({"site_id", "id"}) in _unique_col_sets(
        engine, "diagnosis_findings"
    )
    assert frozenset({"run_id", "finding_identity_hash"}) in _unique_col_sets(
        engine, "diagnosis_findings"
    )
    assert frozenset({"site_id", "id"}) in _unique_col_sets(engine, "chat_sessions")
    assert frozenset({"session_id", "seq"}) in _unique_col_sets(
        engine, "chat_messages"
    )

    # Partial unique: one published config per site
    with engine.connect() as conn:
        pub_pred = conn.execute(
            text(
                """
                SELECT indexdef FROM pg_indexes
                WHERE tablename = 'diagnosis_rule_config_versions'
                  AND indexdef ILIKE '%UNIQUE%'
                  AND indexdef ILIKE '%published%'
                """
            )
        ).fetchall()
    assert pub_pred, "missing partial unique (site_id) WHERE status='published'"

    with engine.connect() as conn:
        agent_pred = conn.execute(
            text(
                """
                SELECT indexdef FROM pg_indexes
                WHERE tablename = 'agent_tasks'
                  AND indexdef ILIKE '%UNIQUE%'
                  AND indexdef ILIKE '%proposed%'
                """
            )
        ).fetchall()
    assert agent_pred, "missing partial unique active agent_tasks"

    fks = _fk_by_name(engine, "diagnosis_findings")
    assert "fk_diagnosis_findings_run" in fks
    assert fks["fk_diagnosis_findings_run"]["options"].get("ondelete") == "CASCADE"
    assert "fk_diagnosis_findings_rule_config" in fks
    assert (
        fks["fk_diagnosis_findings_rule_config"]["options"].get("ondelete")
        == "RESTRICT"
    )
    supersede_fk = fks["fk_diagnosis_findings_superseded_by_run"]
    ondelete = supersede_fk["options"].get("ondelete") or ""
    assert "SET NULL" in ondelete.upper()
    assert "superseded_by_run_id" in ondelete, (
        f"expected column-list SET NULL (superseded_by_run_id), got {ondelete!r}"
    )
    assert set(supersede_fk["constrained_columns"]) == {
        "site_id",
        "superseded_by_run_id",
    }


@requires_postgres
def test_findings_immutable_ack_dismiss_and_supersede(db: Session):
    site = _site(db)
    cfg = _rule_config(db, site, status="published")
    old_run = _run(db, site, cfg, status="complete")
    finding = _finding(db, site, old_run, cfg, status="open")
    new_run = _run(db, site, cfg, status="complete")

    # ack allowed
    db.execute(
        text("UPDATE diagnosis_findings SET status='acknowledged' WHERE id=:id"),
        {"id": finding.id},
    )
    db.flush()

    # dismiss allowed
    db.execute(
        text("UPDATE diagnosis_findings SET status='dismissed' WHERE id=:id"),
        {"id": finding.id},
    )
    db.flush()

    # reset to open for supersede path (via re-insert style: use new finding)
    finding2 = _finding(db, site, old_run, cfg, status="open")
    db.execute(
        text(
            """
            UPDATE diagnosis_findings
            SET status='superseded', superseded_by_run_id=:nid
            WHERE id=:id
            """
        ),
        {"id": finding2.id, "nid": new_run.id},
    )
    db.flush()

    # evidence mutation forbidden after terminal
    finding3 = _finding(db, site, old_run, cfg, status="open")
    with pytest.raises(DBAPIError):
        db.execute(
            text(
                "UPDATE diagnosis_findings SET evidence=CAST(:ev AS jsonb) WHERE id=:id"
            ),
            {"id": finding3.id, "ev": '{"x": 1}'},
        )
        db.flush()
    db.rollback()


@requires_postgres
def test_findings_immutable_forbids_open_blocked_mutation(db: Session):
    site = _site(db)
    cfg = _rule_config(db, site, status="published")
    run = _run(db, site, cfg, status="complete")
    finding = _finding(db, site, run, cfg, status="open")

    with pytest.raises(DBAPIError):
        db.execute(
            text(
                """
                UPDATE diagnosis_findings
                SET status='blocked', blocked_reason='x'
                WHERE id=:id
                """
            ),
            {"id": finding.id},
        )
        db.flush()
    db.rollback()


@requires_postgres
def test_superseded_by_run_fk_set_null_column_only(db: Session):
    site = _site(db)
    cfg = _rule_config(db, site, status="published")
    old_run = _run(db, site, cfg, status="complete")
    new_run = _run(db, site, cfg, status="complete")
    finding = _finding(db, site, old_run, cfg, status="open")
    db.execute(
        text(
            """
            UPDATE diagnosis_findings
            SET status='superseded', superseded_by_run_id=:nid
            WHERE id=:id
            """
        ),
        {"id": finding.id, "nid": new_run.id},
    )
    db.flush()

    # Delete superseding run: only superseded_by_run_id nulls; finding/site survive
    db.execute(text("DELETE FROM diagnosis_runs WHERE id=:id"), {"id": new_run.id})
    db.flush()
    row = db.execute(
        text(
            """
            SELECT site_id, run_id, status, superseded_by_run_id
            FROM diagnosis_findings WHERE id=:id
            """
        ),
        {"id": finding.id},
    ).mappings().one()
    assert row["site_id"] == site.id
    assert row["run_id"] == old_run.id
    assert row["status"] == "superseded"
    assert row["superseded_by_run_id"] is None
    db.rollback()
