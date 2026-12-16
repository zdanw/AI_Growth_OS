"""Phase-3 GEO tables (DATA_DICTIONARY_PHASE3 §6–11).

Revision ID: 20261216_0009
Revises: 20261216_0008
Create Date: 2026-12-16
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
from sqlalchemy import inspect

revision: str = "20261216_0009"
down_revision: Union[str, Sequence[str], None] = "20261216_0008"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

PHASE3_GEO_TABLES = (
    "geo_question_banks",
    "geo_question_bank_versions",
    "geo_runs",
    "geo_collection_slots",
    "geo_slot_status_events",
    "geo_parse_jobs",
    "geo_raw_answers",
    "geo_citation_verification_events",
    "geo_metric_snapshots",
    "geo_findings",
)


def upgrade() -> None:
    import app.models  # noqa: F401
    from app.db import Base

    bind = op.get_bind()
    existing = set(inspect(bind).get_table_names())
    missing = [
        Base.metadata.tables[name]
        for name in PHASE3_GEO_TABLES
        if name not in existing and name in Base.metadata.tables
    ]
    if missing:
        Base.metadata.create_all(bind=bind, tables=missing)


def downgrade() -> None:
    for name in reversed(PHASE3_GEO_TABLES):
        op.execute(f"DROP TABLE IF EXISTS {name} CASCADE")
