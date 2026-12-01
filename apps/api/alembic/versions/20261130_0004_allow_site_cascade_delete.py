"""Allow immutable version DELETE during site cascade.

Revision ID: 20261130_0004
Revises: 20261130_0003
Create Date: 2026-12-01

Site deletion cascades into identity_rule_versions / url_relation_versions /
site_config_versions. Those tables forbid DELETE via trigger; allow only when
the transaction sets ``app.allow_site_cascade_delete=on`` (transaction-local).
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "20261130_0004"
down_revision: Union[str, Sequence[str], None] = "20261130_0003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        CREATE OR REPLACE FUNCTION forbid_immutable_version_mutation()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
          IF TG_OP = 'DELETE'
             AND current_setting('app.allow_site_cascade_delete', true) = 'on' THEN
            RETURN OLD;
          END IF;
          RAISE EXCEPTION '% is immutable: % not allowed', TG_TABLE_NAME, TG_OP
            USING ERRCODE = 'integrity_constraint_violation';
        END;
        $$;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        CREATE OR REPLACE FUNCTION forbid_immutable_version_mutation()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
          RAISE EXCEPTION '% is immutable: % not allowed', TG_TABLE_NAME, TG_OP
            USING ERRCODE = 'integrity_constraint_violation';
        END;
        $$;
        """
    )
