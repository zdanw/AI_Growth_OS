"""Immutable triggers for site_config_versions.

Revision ID: 20261130_0003
Revises: 20261130_0002
Create Date: 2026-11-30

"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "20261130_0003"
down_revision: Union[str, Sequence[str], None] = "20261130_0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Reuses forbid_immutable_version_mutation() from 20261130_0002
    op.execute(
        """
        CREATE TRIGGER site_config_versions_forbid_update
        BEFORE UPDATE ON site_config_versions
        FOR EACH ROW
        EXECUTE FUNCTION forbid_immutable_version_mutation();
        """
    )
    op.execute(
        """
        CREATE TRIGGER site_config_versions_forbid_delete
        BEFORE DELETE ON site_config_versions
        FOR EACH ROW
        EXECUTE FUNCTION forbid_immutable_version_mutation();
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS site_config_versions_forbid_update ON site_config_versions")
    op.execute("DROP TRIGGER IF EXISTS site_config_versions_forbid_delete ON site_config_versions")
