"""Backfill empty url_relation_versions v1 for sites created before init hook.

Revision ID: 20261202_0006
Revises: 20261201_0005
Create Date: 2026-12-02
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "20261202_0006"
down_revision: Union[str, Sequence[str], None] = "20261201_0005"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# sha256 of canonical JSON {"edges":[]} (matches services.url_relations.graph_hash)
EMPTY_GRAPH_HASH = (
    "4727d0a89be7999b4f4d81c4774594c9726b02c1bd8ebcb15a8109edca0d2f92"
)


def upgrade() -> None:
    # The LPV manifest path is read-only now; every existing site needs a pin.
    op.execute(
        f"""
        INSERT INTO url_relation_versions (id, site_id, version, graph_json, graph_hash)
        SELECT gen_random_uuid(), s.id, 1, '{{"edges": []}}'::jsonb, '{EMPTY_GRAPH_HASH}'
        FROM sites s
        WHERE NOT EXISTS (
            SELECT 1 FROM url_relation_versions v WHERE v.site_id = s.id
        )
        """
    )


def downgrade() -> None:
    # Data backfill only; do not delete relation versions on downgrade.
    pass
