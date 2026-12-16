"""Shared GEO helpers (fingerprint, platforms, errors)."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from app.services.scope_hash import normalize_scope

GEO_RULESET_VERSION = "phase3-r6-geo-v1"
GEO_PARSER_VERSION = "geo-parser-v1"
ALLOWED_PLATFORMS = frozenset({"chatgpt", "gemini", "perplexity", "other"})

TAU_ANSWER = 0.8
TAU_PARSE = 0.8
TAU_PLAT = 0.6
TAU_CITE = 0.8
MIN_N = 10
MIN_CITE = 5


class GeoError(Exception):
    def __init__(self, code: str, message: str, http_status: int = 422) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status


def normalize_platforms(raw: list[Any] | None) -> list[str]:
    if not raw:
        raise GeoError("validation_error", "platforms required")
    out: list[str] = []
    seen: set[str] = set()
    for item in raw:
        p = str(item).strip().lower()
        if p not in ALLOWED_PLATFORMS:
            raise GeoError("validation_error", f"invalid platform: {item}")
        if p not in seen:
            seen.add(p)
            out.append(p)
    out.sort()
    if not out:
        raise GeoError("validation_error", "platforms required")
    return out


def sha256_v1(payload: dict[str, Any]) -> str:
    canon = json.dumps(
        normalize_scope(payload),
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=False,
    )
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


def request_fingerprint(*, bank_version_id: str, platforms: list[str]) -> str:
    return sha256_v1(
        {"bank_version_id": str(bank_version_id), "platforms": list(platforms)}
    )


__all__ = [
    "ALLOWED_PLATFORMS",
    "GEO_PARSER_VERSION",
    "GEO_RULESET_VERSION",
    "GeoError",
    "MIN_CITE",
    "MIN_N",
    "TAU_ANSWER",
    "TAU_CITE",
    "TAU_PARSE",
    "TAU_PLAT",
    "normalize_platforms",
    "request_fingerprint",
]
