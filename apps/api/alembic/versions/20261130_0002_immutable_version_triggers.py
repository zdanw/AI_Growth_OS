"""Immutable triggers for identity_rule_versions and url_relation_versions.

Revision ID: 20261130_0002
Revises: 20261130_0001
Create Date: 2026-11-30

"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "20261130_0002"
down_revision: Union[str, Sequence[str], None] = "20261130_0001"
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
          RAISE EXCEPTION '% is immutable: % not allowed', TG_TABLE_NAME, TG_OP
            USING ERRCODE = 'integrity_constraint_violation';
        END;
        $$;
        """
    )

    for table in ("identity_rule_versions", "url_relation_versions"):
        op.execute(
            f"""
            CREATE TRIGGER {table}_forbid_update
            BEFORE UPDATE ON {table}
            FOR EACH ROW
            EXECUTE FUNCTION forbid_immutable_version_mutation();
            """
        )
        op.execute(
            f"""
            CREATE TRIGGER {table}_forbid_delete
            BEFORE DELETE ON {table}
            FOR EACH ROW
            EXECUTE FUNCTION forbid_immutable_version_mutation();
            """
        )


def downgrade() -> None:
    for table in ("identity_rule_versions", "url_relation_versions"):
        op.execute(f"DROP TRIGGER IF EXISTS {table}_forbid_update ON {table}")
        op.execute(f"DROP TRIGGER IF EXISTS {table}_forbid_delete ON {table}")
    op.execute("DROP FUNCTION IF EXISTS forbid_immutable_version_mutation()")
