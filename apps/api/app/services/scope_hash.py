"""extraction_scope_hash sha256_v1 (Phase3 D27)."""

from __future__ import annotations

import hashlib
import json
import unicodedata
from typing import Any

SCOPE_HASH_ALGORITHM = "sha256_v1"
_SET_KEYS = frozenset({"target_pages", "platforms"})


def _canon_num(n: float | int) -> int | float:
    if isinstance(n, bool):
        raise TypeError("bool is not a number here")
    if isinstance(n, int):
        return n
    if n != n or n in (float("inf"), float("-inf")):
        raise ValueError("NaN/Infinity forbidden")
    # 1.0 → 1
    if float(n).is_integer():
        return int(n)
    # shortest without trailing zeros via format
    s = f"{n:.15g}"
    if "e" in s or "E" in s:
        s = format(float(s), "f").rstrip("0").rstrip(".")
        if "." not in s:
            return int(s)
        return float(s)
    return float(s) if "." in s else int(s)


def normalize_scope(value: Any, *, key: str | None = None) -> Any:
    if isinstance(value, dict):
        items = sorted(value.items(), key=lambda kv: [ord(c) for c in kv[0]])
        return {k: normalize_scope(v, key=k) for k, v in items}
    if isinstance(value, list):
        items = [normalize_scope(x) for x in value]
        if key in _SET_KEYS:
            seen: set[str] = set()
            uniq: list[Any] = []
            for x in items:
                t = json.dumps(x, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
                if t not in seen:
                    seen.add(t)
                    uniq.append(x)
            uniq.sort(
                key=lambda x: json.dumps(x, ensure_ascii=False, separators=(",", ":"))
            )
            return uniq
        return items
    if isinstance(value, str):
        return unicodedata.normalize("NFC", value)
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, (int, float)):
        return _canon_num(value)
    raise TypeError(f"unsupported scope type: {type(value)!r}")


def canonical_scope_json(scope: dict[str, Any]) -> str:
    if "export_kind" not in scope:
        raise ValueError("extraction_scope must contain export_kind")
    return json.dumps(
        normalize_scope(scope),
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=False,
    )


def extraction_scope_hash(scope: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_scope_json(scope).encode("utf-8")).hexdigest()


__all__ = [
    "SCOPE_HASH_ALGORITHM",
    "canonical_scope_json",
    "extraction_scope_hash",
    "normalize_scope",
]
