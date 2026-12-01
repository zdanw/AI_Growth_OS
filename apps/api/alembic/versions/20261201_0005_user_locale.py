"""Add users.locale for bilingual preference.

Revision ID: 20261201_0005
Revises: 20261130_0004
Create Date: 2026-12-01
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "20261201_0005"
down_revision: Union[str, Sequence[str], None] = "20261130_0004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 0001 uses Base.metadata.create_all from current ORM; fresh upgrades may
    # already have users.locale. Keep this idempotent for existing databases.
    op.execute(
        """
        ALTER TABLE users
        ADD COLUMN IF NOT EXISTS locale TEXT DEFAULT 'zh-CN' NOT NULL
        """
    )


def downgrade() -> None:
    op.drop_column("users", "locale")
