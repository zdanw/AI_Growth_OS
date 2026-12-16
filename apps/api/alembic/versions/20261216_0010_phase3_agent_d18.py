"""Phase-3 Agent D18 A–D: source_kind dual UK + task_type expansion.

Revision ID: 20261216_0010
Revises: 20261216_0009
Create Date: 2026-12-16

A: add nullable source_kind / seo_finding_id / geo_finding_id
B: backfill SEO rows
C: finding_id nullable
D: source CHECK, expanded task_type CHECK, dual partial UKs, composite FKs;
   drop old active UK on finding_id
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "20261216_0010"
down_revision: Union[str, Sequence[str], None] = "20261216_0009"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # --- A ---
    op.execute(
        """
        ALTER TABLE agent_tasks
          ADD COLUMN IF NOT EXISTS source_kind text,
          ADD COLUMN IF NOT EXISTS seo_finding_id uuid,
          ADD COLUMN IF NOT EXISTS geo_finding_id uuid
        """
    )

    # --- B ---
    op.execute(
        """
        UPDATE agent_tasks
           SET source_kind = 'seo_finding',
               seo_finding_id = finding_id
         WHERE finding_id IS NOT NULL
           AND (source_kind IS NULL OR seo_finding_id IS NULL)
        """
    )

    # --- C ---
    op.execute("ALTER TABLE agent_tasks ALTER COLUMN finding_id DROP NOT NULL")

    # --- D: drop old UK + old task_type CHECK, add new constraints ---
    op.execute("DROP INDEX IF EXISTS uq_agent_tasks_active_finding_type")

    op.execute(
        """
        ALTER TABLE agent_tasks
          DROP CONSTRAINT IF EXISTS ck_agent_tasks_task_type
        """
    )
    op.execute(
        """
        ALTER TABLE agent_tasks
          ADD CONSTRAINT ck_agent_tasks_task_type
          CHECK (task_type IN (
            'suggestion_brief',
            'content_update_plan',
            'observation_checklist',
            'backlink_need_brief',
            'backlink_opportunity_brief',
            'geo_mention_brief',
            'geo_citation_brief',
            'geo_competitor_brief'
          ))
        """
    )

    op.execute(
        """
        ALTER TABLE agent_tasks
          DROP CONSTRAINT IF EXISTS ck_agent_tasks_source
        """
    )
    op.execute(
        """
        ALTER TABLE agent_tasks
          ADD CONSTRAINT ck_agent_tasks_source
          CHECK (
            (
              source_kind = 'seo_finding'
              AND seo_finding_id IS NOT NULL
              AND geo_finding_id IS NULL
            )
            OR
            (
              source_kind = 'geo_finding'
              AND geo_finding_id IS NOT NULL
              AND seo_finding_id IS NULL
            )
          )
        """
    )

    op.execute(
        """
        ALTER TABLE agent_tasks
          DROP CONSTRAINT IF EXISTS fk_agent_tasks_seo
        """
    )
    op.execute(
        """
        ALTER TABLE agent_tasks
          ADD CONSTRAINT fk_agent_tasks_seo
          FOREIGN KEY (site_id, seo_finding_id)
          REFERENCES diagnosis_findings (site_id, id)
          ON DELETE CASCADE
        """
    )

    op.execute(
        """
        ALTER TABLE agent_tasks
          DROP CONSTRAINT IF EXISTS fk_agent_tasks_geo
        """
    )
    op.execute(
        """
        ALTER TABLE agent_tasks
          ADD CONSTRAINT fk_agent_tasks_geo
          FOREIGN KEY (site_id, geo_finding_id)
          REFERENCES geo_findings (site_id, id)
          ON DELETE CASCADE
        """
    )

    op.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS uq_agent_tasks_active_seo_type
          ON agent_tasks (site_id, seo_finding_id, task_type)
          WHERE source_kind = 'seo_finding'
            AND status IN ('proposed','approved','blocked')
        """
    )
    op.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS uq_agent_tasks_active_geo_type
          ON agent_tasks (site_id, geo_finding_id, task_type)
          WHERE source_kind = 'geo_finding'
            AND status IN ('proposed','approved','blocked')
        """
    )

    # Keep legacy fk_agent_tasks_finding for dual-write alias until optional G.


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS uq_agent_tasks_active_geo_type")
    op.execute("DROP INDEX IF EXISTS uq_agent_tasks_active_seo_type")
    op.execute("ALTER TABLE agent_tasks DROP CONSTRAINT IF EXISTS fk_agent_tasks_geo")
    op.execute("ALTER TABLE agent_tasks DROP CONSTRAINT IF EXISTS fk_agent_tasks_seo")
    op.execute("ALTER TABLE agent_tasks DROP CONSTRAINT IF EXISTS ck_agent_tasks_source")
    op.execute("ALTER TABLE agent_tasks DROP CONSTRAINT IF EXISTS ck_agent_tasks_task_type")
    op.execute(
        """
        ALTER TABLE agent_tasks
          ADD CONSTRAINT ck_agent_tasks_task_type
          CHECK (task_type IN (
            'suggestion_brief', 'content_update_plan', 'observation_checklist'
          ))
        """
    )
    op.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS uq_agent_tasks_active_finding_type
          ON agent_tasks (site_id, finding_id, task_type)
          WHERE status IN ('proposed','approved','blocked')
        """
    )
    op.execute(
        """
        UPDATE agent_tasks
           SET finding_id = seo_finding_id
         WHERE finding_id IS NULL AND seo_finding_id IS NOT NULL
        """
    )
    op.execute("ALTER TABLE agent_tasks ALTER COLUMN finding_id SET NOT NULL")
    op.execute("ALTER TABLE agent_tasks DROP COLUMN IF EXISTS geo_finding_id")
    op.execute("ALTER TABLE agent_tasks DROP COLUMN IF EXISTS seo_finding_id")
    op.execute("ALTER TABLE agent_tasks DROP COLUMN IF EXISTS source_kind")
