"""Phase-3 backlink tables (DATA_DICTIONARY_PHASE3 ERRATA-1).

Revision ID: 20261216_0008
Revises: 20261209_0007
Create Date: 2026-12-16

Creates backlink scopes/jobs/edges/observations/coverage/competitor_sets.
Safe when create_all already materialized models (checkfirst).
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
from sqlalchemy import inspect

revision: str = "20261216_0008"
down_revision: Union[str, Sequence[str], None] = "20261209_0007"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

PHASE3_BACKLINK_TABLES = (
    "backlink_import_scopes",
    "backlink_import_jobs",
    "backlink_edges",
    "backlink_page_observations",
    "backlink_coverage",
    "backlink_competitor_sets",
)


def upgrade() -> None:
    import app.models  # noqa: F401
    from app.db import Base

    bind = op.get_bind()
    existing = set(inspect(bind).get_table_names())
    missing = [
        Base.metadata.tables[name]
        for name in PHASE3_BACKLINK_TABLES
        if name not in existing and name in Base.metadata.tables
    ]
    if missing:
        Base.metadata.create_all(bind=bind, tables=missing)


def downgrade() -> None:
    for name in reversed(PHASE3_BACKLINK_TABLES):
        op.execute(f"DROP TABLE IF EXISTS {name} CASCADE")
