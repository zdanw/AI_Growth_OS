"""Golden tests for domain_norm_v1."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.services.domain_norm import (
    DOMAIN_NORM_VERSION,
    PSL_CONTENT_SHA256,
    PSL_VERSION,
    DomainNormError,
    normalize_domain,
)

FIXTURE = (
    Path(__file__).resolve().parents[3]
    / "docs"
    / "qa"
    / "fixtures"
    / "backlinks"
    / "domain_norm_golden.json"
)


def test_domain_norm_golden():
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert data["algorithm"] == DOMAIN_NORM_VERSION
    assert data["psl_version"] == PSL_VERSION
    assert data["psl_content_sha256"] == PSL_CONTENT_SHA256
    for case in data["cases"]:
        raw = case["input"]
        if case.get("reject"):
            with pytest.raises(DomainNormError):
                normalize_domain(raw)
        else:
            assert normalize_domain(raw) == case["expected"], case
