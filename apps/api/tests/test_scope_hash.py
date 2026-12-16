"""Golden tests for extraction_scope_hash sha256_v1."""

from __future__ import annotations

import json
from pathlib import Path

from app.services.scope_hash import (
    SCOPE_HASH_ALGORITHM,
    canonical_scope_json,
    extraction_scope_hash,
)

FIXTURE = (
    Path(__file__).resolve().parents[3]
    / "docs"
    / "qa"
    / "fixtures"
    / "backlinks"
    / "scope_hash_golden.json"
)


def test_scope_hash_golden():
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert data["algorithm"] == SCOPE_HASH_ALGORITHM
    for case in data["cases"]:
        digests = {extraction_scope_hash(inp) for inp in case["inputs"]}
        assert len(digests) == 1, case["id"]
        assert digests.pop() == case["sha256_hex"], case["id"]
        assert canonical_scope_json(case["inputs"][0]) == case["canonical_json"]
