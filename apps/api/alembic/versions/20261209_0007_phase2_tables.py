"""Phase-2 tables + triggers (DATA_DICTIONARY_PHASE2).

Revision ID: 20261209_0007
Revises: 20261202_0006
Create Date: 2026-12-09

Creates 8 new tables (no llm_reservation_tombstones) and §8 triggers.
Safe when 0001 create_all already materialized models (checkfirst).
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
from sqlalchemy import inspect

revision: str = "20261209_0007"
down_revision: Union[str, Sequence[str], None] = "20261202_0006"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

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


def upgrade() -> None:
    import app.models  # noqa: F401
    from app.db import Base

    bind = op.get_bind()
    existing = set(inspect(bind).get_table_names())
    missing = [
        Base.metadata.tables[name]
        for name in PHASE2_TABLES
        if name not in existing and name in Base.metadata.tables
    ]
    if missing:
        Base.metadata.create_all(bind=bind, tables=missing)

    # Ensure column-list SET NULL (superseded_by_run_id) even if an older
    # create_all emitted plain ON DELETE SET NULL.
    op.execute(
        """
        ALTER TABLE diagnosis_findings
          DROP CONSTRAINT IF EXISTS fk_diagnosis_findings_superseded_by_run
        """
    )
    op.execute(
        """
        ALTER TABLE diagnosis_findings
          ADD CONSTRAINT fk_diagnosis_findings_superseded_by_run
          FOREIGN KEY (site_id, superseded_by_run_id)
          REFERENCES diagnosis_runs (site_id, id)
          ON DELETE SET NULL (superseded_by_run_id)
        """
    )

    # --- llm_usage_events: append-only ---
    op.execute(
        """
        CREATE OR REPLACE FUNCTION trg_llm_usage_append_only_fn()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
          RAISE EXCEPTION 'llm_usage_events is append-only: % not allowed', TG_OP
            USING ERRCODE = 'integrity_constraint_violation';
        END;
        $$;
        """
    )
    op.execute("DROP TRIGGER IF EXISTS trg_llm_usage_append_only ON llm_usage_events")
    op.execute(
        """
        CREATE TRIGGER trg_llm_usage_append_only
        BEFORE UPDATE OR DELETE ON llm_usage_events
        FOR EACH ROW
        EXECUTE FUNCTION trg_llm_usage_append_only_fn();
        """
    )

    # --- diagnosis_rule_config_versions: status-only publish switch ---
    op.execute(
        """
        CREATE OR REPLACE FUNCTION trg_rule_config_publish_switch_fn()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
          IF TG_OP = 'DELETE' THEN
            RAISE EXCEPTION 'diagnosis_rule_config_versions delete not allowed'
              USING ERRCODE = 'integrity_constraint_violation';
          END IF;
          IF NEW.id IS DISTINCT FROM OLD.id
             OR NEW.site_id IS DISTINCT FROM OLD.site_id
             OR NEW.version IS DISTINCT FROM OLD.version
             OR NEW.config_json IS DISTINCT FROM OLD.config_json
             OR NEW.config_hash IS DISTINCT FROM OLD.config_hash
             OR NEW.created_by IS DISTINCT FROM OLD.created_by
             OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
            RAISE EXCEPTION 'diagnosis_rule_config_versions immutable columns'
              USING ERRCODE = 'integrity_constraint_violation';
          END IF;
          IF OLD.status = NEW.status AND NEW.published_at IS NOT DISTINCT FROM OLD.published_at THEN
            RETURN NEW;
          END IF;
          IF NOT (
            (OLD.status = 'draft' AND NEW.status = 'published')
            OR (OLD.status = 'published' AND NEW.status = 'superseded')
          ) THEN
            RAISE EXCEPTION 'illegal rule config status transition: % -> %',
              OLD.status, NEW.status
              USING ERRCODE = 'integrity_constraint_violation';
          END IF;
          RETURN NEW;
        END;
        $$;
        """
    )
    op.execute(
        "DROP TRIGGER IF EXISTS trg_rule_config_publish_switch "
        "ON diagnosis_rule_config_versions"
    )
    op.execute(
        """
        CREATE TRIGGER trg_rule_config_publish_switch
        BEFORE UPDATE OR DELETE ON diagnosis_rule_config_versions
        FOR EACH ROW
        EXECUTE FUNCTION trg_rule_config_publish_switch_fn();
        """
    )

    # --- diagnosis_runs: evidence_snapshot_json write-once ---
    op.execute(
        """
        CREATE OR REPLACE FUNCTION trg_runs_snapshot_write_once_fn()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
          IF OLD.evidence_snapshot_json IS NULL
             AND NEW.evidence_snapshot_json IS NOT NULL THEN
            RETURN NEW;
          END IF;
          IF OLD.evidence_snapshot_json IS NOT DISTINCT FROM NEW.evidence_snapshot_json THEN
            RETURN NEW;
          END IF;
          RAISE EXCEPTION 'diagnosis_runs.evidence_snapshot_json is write-once'
            USING ERRCODE = 'integrity_constraint_violation';
        END;
        $$;
        """
    )
    op.execute(
        "DROP TRIGGER IF EXISTS trg_runs_snapshot_write_once ON diagnosis_runs"
    )
    op.execute(
        """
        CREATE TRIGGER trg_runs_snapshot_write_once
        BEFORE UPDATE ON diagnosis_runs
        FOR EACH ROW
        EXECUTE FUNCTION trg_runs_snapshot_write_once_fn();
        """
    )

    # --- agent_tasks: §7 combo + human status transitions ---
    op.execute(
        """
        CREATE OR REPLACE FUNCTION trg_agent_tasks_combo_fn()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
          IF TG_OP = 'INSERT' THEN
            IF NOT (
              (NEW.status IS NULL AND NEW.generation_status IN ('pending','running','failed'))
              OR (NEW.status IS NOT NULL AND NEW.generation_status = 'succeeded')
            ) THEN
              RAISE EXCEPTION 'agent_tasks illegal generation/status combo on insert'
                USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            IF NEW.status IS NOT NULL AND NEW.status NOT IN ('proposed') THEN
              RAISE EXCEPTION 'agent_tasks insert status must be NULL or proposed'
                USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            RETURN NEW;
          END IF;

          -- generation path while human status still NULL
          IF OLD.status IS NULL AND NEW.status IS NULL THEN
            IF NOT (
              (OLD.generation_status = 'pending' AND NEW.generation_status IN ('pending','running','failed'))
              OR (OLD.generation_status = 'running' AND NEW.generation_status IN ('running','succeeded','failed'))
              OR (OLD.generation_status = 'failed' AND NEW.generation_status IN ('failed','running'))
              OR (OLD.generation_status = NEW.generation_status)
            ) THEN
              RAISE EXCEPTION 'illegal agent_tasks generation transition: % -> %',
                OLD.generation_status, NEW.generation_status
                USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            RETURN NEW;
          END IF;

          -- succeed → proposed
          IF OLD.status IS NULL AND NEW.status IS NOT NULL THEN
            IF NEW.generation_status <> 'succeeded'
               OR OLD.generation_status NOT IN ('running', 'succeeded')
               OR NEW.status <> 'proposed' THEN
              RAISE EXCEPTION 'agent_tasks may only enter proposed after succeeded'
                USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            RETURN NEW;
          END IF;

          -- human state machine
          IF OLD.status IS NOT NULL AND NEW.status IS NOT NULL THEN
            IF NEW.generation_status <> 'succeeded' THEN
              RAISE EXCEPTION 'agent_tasks generation_status must stay succeeded'
                USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            IF OLD.status = NEW.status THEN
              RETURN NEW;
            END IF;
            IF NOT (
              (OLD.status = 'proposed' AND NEW.status IN ('approved', 'dismissed'))
              OR (OLD.status = 'approved' AND NEW.status IN ('completed', 'blocked', 'dismissed'))
              OR (OLD.status = 'blocked' AND NEW.status IN ('completed', 'approved', 'dismissed'))
              OR (OLD.status = 'dismissed' AND NEW.status = 'proposed')
            ) THEN
              RAISE EXCEPTION 'illegal agent_tasks status transition: % -> %',
                OLD.status, NEW.status
                USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            RETURN NEW;
          END IF;

          RAISE EXCEPTION 'illegal agent_tasks update'
            USING ERRCODE = 'integrity_constraint_violation';
        END;
        $$;
        """
    )
    op.execute("DROP TRIGGER IF EXISTS trg_agent_tasks_combo ON agent_tasks")
    op.execute(
        """
        CREATE TRIGGER trg_agent_tasks_combo
        BEFORE INSERT OR UPDATE ON agent_tasks
        FOR EACH ROW
        EXECUTE FUNCTION trg_agent_tasks_combo_fn();
        """
    )

    # --- diagnosis_findings: immutable after run terminal ---
    # Whitelist: acknowledged/dismissed user transitions; supersede flow
    # (status→superseded + superseded_by_run_id); rule_disabled tag;
    # SET NULL cleanup of superseded_by_run_id. Forbid open→blocked / evidence.
    op.execute(
        """
        CREATE OR REPLACE FUNCTION trg_findings_immutable_fn()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
          run_status text;
        BEGIN
          IF TG_OP = 'DELETE'
             AND current_setting('app.allow_site_cascade_delete', true) = 'on' THEN
            RETURN OLD;
          END IF;

          SELECT status INTO run_status FROM diagnosis_runs
          WHERE id = COALESCE(NEW.run_id, OLD.run_id)
            AND site_id = COALESCE(NEW.site_id, OLD.site_id);

          IF run_status IS NULL OR run_status NOT IN ('complete', 'failed') THEN
            IF TG_OP = 'DELETE' THEN
              RETURN OLD;
            END IF;
            RETURN NEW;
          END IF;

          IF TG_OP = 'DELETE' THEN
            RAISE EXCEPTION 'diagnosis_findings immutable after run terminal'
              USING ERRCODE = 'integrity_constraint_violation';
          END IF;

          -- core payload immutable
          IF NEW.id IS DISTINCT FROM OLD.id
             OR NEW.run_id IS DISTINCT FROM OLD.run_id
             OR NEW.site_id IS DISTINCT FROM OLD.site_id
             OR NEW.finding_identity_hash IS DISTINCT FROM OLD.finding_identity_hash
             OR NEW.rule_id IS DISTINCT FROM OLD.rule_id
             OR NEW.causal_layer IS DISTINCT FROM OLD.causal_layer
             OR NEW.severity IS DISTINCT FROM OLD.severity
             OR NEW.title IS DISTINCT FROM OLD.title
             OR NEW.detail IS DISTINCT FROM OLD.detail
             OR NEW.evidence IS DISTINCT FROM OLD.evidence
             OR NEW.rule_config_version_id IS DISTINCT FROM OLD.rule_config_version_id
             OR NEW.ruleset_version IS DISTINCT FROM OLD.ruleset_version
             OR NEW.created_at IS DISTINCT FROM OLD.created_at
             OR NEW.blocked_reason IS DISTINCT FROM OLD.blocked_reason THEN
            RAISE EXCEPTION 'diagnosis_findings immutable columns after run terminal'
              USING ERRCODE = 'integrity_constraint_violation';
          END IF;

          -- no-op
          IF NEW.status IS NOT DISTINCT FROM OLD.status
             AND NEW.superseded_by_run_id IS NOT DISTINCT FROM OLD.superseded_by_run_id
             AND NEW.rule_disabled IS NOT DISTINCT FROM OLD.rule_disabled THEN
            RETURN NEW;
          END IF;

          -- user acknowledged/dismissed whitelist (from open/ack/dismissed)
          IF NEW.superseded_by_run_id IS NOT DISTINCT FROM OLD.superseded_by_run_id
             AND NEW.rule_disabled IS NOT DISTINCT FROM OLD.rule_disabled
             AND OLD.status IN ('open', 'acknowledged', 'dismissed')
             AND NEW.status IN ('acknowledged', 'dismissed') THEN
            RETURN NEW;
          END IF;

          -- system supersede: open → superseded + superseded_by_run_id
          IF OLD.status = 'open'
             AND NEW.status = 'superseded'
             AND NEW.superseded_by_run_id IS NOT NULL THEN
            RETURN NEW;
          END IF;

          -- FK ON DELETE SET NULL (superseded_by_run_id) cleanup
          IF OLD.status = 'superseded'
             AND NEW.status = 'superseded'
             AND OLD.superseded_by_run_id IS NOT NULL
             AND NEW.superseded_by_run_id IS NULL
             AND NEW.rule_disabled IS NOT DISTINCT FROM OLD.rule_disabled THEN
            RETURN NEW;
          END IF;

          -- rule_disabled tagging only
          IF NEW.status IS NOT DISTINCT FROM OLD.status
             AND NEW.superseded_by_run_id IS NOT DISTINCT FROM OLD.superseded_by_run_id
             AND NEW.rule_disabled IS DISTINCT FROM OLD.rule_disabled THEN
            RETURN NEW;
          END IF;

          RAISE EXCEPTION 'diagnosis_findings status whitelist violation'
            USING ERRCODE = 'integrity_constraint_violation';
        END;
        $$;
        """
    )
    op.execute(
        "DROP TRIGGER IF EXISTS trg_findings_immutable ON diagnosis_findings"
    )
    op.execute(
        """
        CREATE TRIGGER trg_findings_immutable
        BEFORE UPDATE OR DELETE ON diagnosis_findings
        FOR EACH ROW
        EXECUTE FUNCTION trg_findings_immutable_fn();
        """
    )

    # --- llm_reservations: state machine + 365d retention delete ---
    op.execute(
        """
        CREATE OR REPLACE FUNCTION trg_llm_reservation_state_fn()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
          terminal boolean;
          only_redis boolean;
        BEGIN
          IF TG_OP = 'DELETE' THEN
            IF OLD.state NOT IN ('succeeded', 'failed', 'unknown') THEN
              RAISE EXCEPTION 'llm_reservations delete only for terminal rows'
                USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            IF OLD.terminal_at IS NULL
               OR OLD.terminal_at >= (now() - interval '365 days') THEN
              RAISE EXCEPTION
                'llm_reservations delete requires terminal_at < now()-365d'
                USING ERRCODE = 'integrity_constraint_violation';
            END IF;
            RETURN OLD;
          END IF;

          terminal := OLD.state IN ('succeeded', 'failed', 'unknown');
          IF terminal THEN
            only_redis :=
              NEW.redis_synced IS DISTINCT FROM OLD.redis_synced
              AND NEW.id IS NOT DISTINCT FROM OLD.id
              AND NEW.site_id IS NOT DISTINCT FROM OLD.site_id
              AND NEW.purpose IS NOT DISTINCT FROM OLD.purpose
              AND NEW.logical_request_id IS NOT DISTINCT FROM OLD.logical_request_id
              AND NEW.fingerprint IS NOT DISTINCT FROM OLD.fingerprint
              AND NEW.quota_bucket IS NOT DISTINCT FROM OLD.quota_bucket
              AND NEW.state IS NOT DISTINCT FROM OLD.state
              AND NEW.attempt_count IS NOT DISTINCT FROM OLD.attempt_count
              AND NEW.result_ref IS NOT DISTINCT FROM OLD.result_ref
              AND NEW.error_code IS NOT DISTINCT FROM OLD.error_code
              AND NEW.created_at IS NOT DISTINCT FROM OLD.created_at
              AND NEW.terminal_at IS NOT DISTINCT FROM OLD.terminal_at;
            -- updated_at may bump on redis_synced correction
            IF only_redis THEN
              RETURN NEW;
            END IF;
            RAISE EXCEPTION 'llm_reservations terminal row is immutable'
              USING ERRCODE = 'integrity_constraint_violation';
          END IF;

          IF OLD.state = NEW.state THEN
            RETURN NEW;
          END IF;

          IF NOT (
            (OLD.state = 'reserved' AND NEW.state IN ('dispatched', 'failed'))
            OR (OLD.state = 'dispatched'
                AND NEW.state IN ('succeeded', 'failed', 'unknown'))
          ) THEN
            RAISE EXCEPTION 'illegal llm_reservations transition: % -> %',
              OLD.state, NEW.state
              USING ERRCODE = 'integrity_constraint_violation';
          END IF;

          RETURN NEW;
        END;
        $$;
        """
    )
    op.execute(
        "DROP TRIGGER IF EXISTS trg_llm_reservation_state ON llm_reservations"
    )
    op.execute(
        """
        CREATE TRIGGER trg_llm_reservation_state
        BEFORE UPDATE OR DELETE ON llm_reservations
        FOR EACH ROW
        EXECUTE FUNCTION trg_llm_reservation_state_fn();
        """
    )


def downgrade() -> None:
    op.execute(
        "DROP TRIGGER IF EXISTS trg_llm_reservation_state ON llm_reservations"
    )
    op.execute(
        "DROP TRIGGER IF EXISTS trg_findings_immutable ON diagnosis_findings"
    )
    op.execute("DROP TRIGGER IF EXISTS trg_agent_tasks_combo ON agent_tasks")
    op.execute(
        "DROP TRIGGER IF EXISTS trg_runs_snapshot_write_once ON diagnosis_runs"
    )
    op.execute(
        "DROP TRIGGER IF EXISTS trg_rule_config_publish_switch "
        "ON diagnosis_rule_config_versions"
    )
    op.execute(
        "DROP TRIGGER IF EXISTS trg_llm_usage_append_only ON llm_usage_events"
    )

    op.execute("DROP FUNCTION IF EXISTS trg_llm_reservation_state_fn()")
    op.execute("DROP FUNCTION IF EXISTS trg_findings_immutable_fn()")
    op.execute("DROP FUNCTION IF EXISTS trg_agent_tasks_combo_fn()")
    op.execute("DROP FUNCTION IF EXISTS trg_runs_snapshot_write_once_fn()")
    op.execute("DROP FUNCTION IF EXISTS trg_rule_config_publish_switch_fn()")
    op.execute("DROP FUNCTION IF EXISTS trg_llm_usage_append_only_fn()")

    for table in reversed(PHASE2_TABLES):
        op.execute(f'DROP TABLE IF EXISTS "{table}" CASCADE')
