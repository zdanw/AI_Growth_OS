"""Server-side claims evidence verification (CHAT_CONTEXT_CONTRACT §3.1, frozen).

Seven per-claim checks (existence / site ownership / snapshot pinning /
numeric recompute ≤1% deviation / no incomplete data / currency / freshness).
Verification never blocks the answer; failures degrade the claim to
`unverified` with an audit event (审计留痕) in the caller's transaction.
"""

from __future__ import annotations

import json
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AuditEvent, PageValueRow, SiteValueHead, UrlIdentity
from app.services import values_read

RECOMPUTE_DEVIATION = 0.01  # >1% deviation → unverified (§3.1 rule 4)

_LPV_METRICS = {"realized_value", "landing_page_realized_value"}


class ClaimsSchemaError(ValueError):
    """Raised when the claims payload is not a list."""


def _validate_evidence_ref(ref: Any) -> bool:
    if not isinstance(ref, dict):
        return False
    return all(
        isinstance(ref.get(key), str) and ref.get(key)
        for key in ("source", "table", "row_ref", "metric")
    )


def validate_claims_schema(claims_obj: Any) -> list[dict[str, Any]]:
    """Validate and normalize the claims list; drop malformed claims (T9 §3)."""
    if not isinstance(claims_obj, list):
        raise ClaimsSchemaError("claims must be a list")
    valid: list[dict[str, Any]] = []
    for item in claims_obj:
        if not isinstance(item, dict):
            continue
        claim_text = item.get("claim")
        if not isinstance(claim_text, str) or not claim_text.strip():
            continue
        value = item.get("value")
        if (value is not None and not isinstance(value, (int, float))) or isinstance(
            value, bool
        ):
            continue
        unit = item.get("unit")
        if unit is not None and not isinstance(unit, str):
            continue
        refs = item.get("evidence_refs")
        if refs is None:
            refs = []
        if not isinstance(refs, list):
            continue
        refs = [ref for ref in refs if _validate_evidence_ref(ref)]
        valid.append(
            {"claim": claim_text, "value": value, "unit": unit, "evidence_refs": refs}
        )
    return valid


def parse_model_output(content: str) -> tuple[list[dict[str, Any]], str, bool]:
    """Parse model output `{"claims": [...], "answer": "..."}`.

    Returns (claims, answer, structured). `structured=False` → unparseable,
    caller marks the answer `unverified`. Structured with empty claims is the
    supported「数据不足」format (verify_status NULL).
    """
    text = (content or "").strip()
    candidates = [text]
    if text.startswith("```"):
        inner = text.strip("`")
        if inner.startswith("json"):
            inner = inner[4:]
        candidates.insert(0, inner.strip())
    else:
        start = text.find("{")
        if start > 0:
            candidates.insert(0, text[start:])
    for candidate in candidates:
        try:
            payload = json.loads(candidate)
        except (json.JSONDecodeError, ValueError):
            continue
        if not isinstance(payload, dict):
            continue
        answer = payload.get("answer")
        if not isinstance(answer, str):
            continue
        try:
            claims = validate_claims_schema(payload.get("claims"))
        except ClaimsSchemaError:
            claims = []
        return claims, answer, True
    return [], text, False


def _parse_lpv_row_ref(row_ref: str) -> uuid.UUID | None:
    if not row_ref.startswith("url_identity:"):
        return None
    try:
        return uuid.UUID(row_ref.split(":", 1)[1])
    except (ValueError, IndexError):
        return None


def _resolve_lpv_row(
    db: Session,
    *,
    site_id: uuid.UUID,
    lpv_snapshot_id: uuid.UUID | None,
    url_identity_id: uuid.UUID,
) -> tuple[PageValueRow | None, list[str]]:
    """Resolve the evidence row; returns (row, failure_reasons)."""
    reasons: list[str] = []
    head = values_read.get_site_value_head(
        db,
        site_id=site_id,
        channel=values_read.DEFAULT_CHANNEL,
        window_days=values_read.DEFAULT_WINDOW_DAYS,
    )
    if head is None or head.current_snapshot_id is None:
        return None, ["lpv_head_missing"]
    if head.is_stale:
        return None, ["evidence_stale"]  # §3.1 rule 7
    if lpv_snapshot_id is not None and head.current_snapshot_id != lpv_snapshot_id:
        return None, ["snapshot_superseded"]  # §3.1 rules 3+7
    identity = db.get(UrlIdentity, url_identity_id)
    if identity is None:
        return None, ["evidence_not_found"]  # §3.1 rule 1
    if identity.site_id != site_id:
        return None, ["cross_site_reference"]  # §3.1 rule 2
    row = db.scalar(
        select(PageValueRow).where(
            PageValueRow.snapshot_id == head.current_snapshot_id,
            PageValueRow.url_identity_id == url_identity_id,
        )
    )
    if row is None:
        return None, ["evidence_not_found"]
    return row, reasons


def _recompute_check(
    claim: dict[str, Any], row: PageValueRow
) -> list[str]:
    """Numeric recompute + completeness + currency checks (§3.1 rules 4–6)."""
    reasons: list[str] = []
    metric = claim.get("metric") or ""
    refs = claim.get("evidence_refs") or []
    ref_metric = refs[0].get("metric") if refs and isinstance(refs[0], dict) else None
    metric = metric or ref_metric or ""

    if row.landing_page_realized_value_status != "known":
        reasons.append("incomplete_data")  # §3.1 rule 5

    unit = claim.get("unit")
    if isinstance(unit, str) and len(unit) == 3 and unit != str(row.value_currency):
        reasons.append("currency_mismatch")  # §3.1 rule 6

    value = claim.get("value")
    if metric in _LPV_METRICS and value is not None and not reasons:
        row_value = row.landing_page_realized_value
        if row_value is None:
            reasons.append("not_recomputable")
        elif unit == "%":
            reasons.append("not_recomputable")  # % delta cannot be recomputed
        else:
            row_decimal = Decimal(str(row_value))
            claim_decimal = Decimal(str(value))
            if row_decimal == 0:
                ok = claim_decimal == 0
            else:
                deviation = abs(claim_decimal - row_decimal) / abs(row_decimal)
                ok = deviation <= Decimal(str(RECOMPUTE_DEVIATION))
            if not ok:
                reasons.append("value_mismatch")  # §3.1 rule 4
    return reasons


def verify_claims(
    db: Session,
    claims: list[dict[str, Any]],
    *,
    site_id: uuid.UUID,
    context_fingerprint: str,
    lpv_snapshot_id: uuid.UUID | None = None,
) -> tuple[str, list[dict[str, Any]]]:
    """Verify claims against pinned evidence; returns (verify_status, annotated).

    verify_status: verified | partial | unverified (§3.2 aggregation).
    Failures never raise; each unverified claim gets an audit event.
    """
    annotated: list[dict[str, Any]] = []
    audit_rows: list[AuditEvent] = []
    verified_count = 0

    for claim in claims:
        item = dict(claim)
        refs = item.get("evidence_refs") or []
        reasons: list[str] = []
        if not refs:
            reasons.append("evidence_missing")  # §3.2 unverified 定义

        checked_row: PageValueRow | None = None
        for ref in refs:
            if not isinstance(ref, dict):
                reasons.append("evidence_invalid")
                continue
            source = ref.get("source")
            table = ref.get("table")
            row_ref = ref.get("row_ref")
            if source == "lpv_head" and table == "page_value_rows":
                identity_id = _parse_lpv_row_ref(row_ref or "")
                if identity_id is None:
                    reasons.append("evidence_not_locatable")
                    continue
                row, ref_reasons = _resolve_lpv_row(
                    db,
                    site_id=site_id,
                    lpv_snapshot_id=lpv_snapshot_id,
                    url_identity_id=identity_id,
                )
                if row is None:
                    reasons.extend(ref_reasons or ["evidence_not_found"])
                    continue
                checked_row = row
            else:
                # Whitelist §1.1 covers lpv_head; other sources are not
                # server-verifiable yet → honest unverified (无法校验).
                reasons.append("evidence_source_unverifiable")

        if checked_row is not None:
            reasons.extend(_recompute_check(claim, checked_row))

        if reasons:
            item["verify"] = "unverified"
            item["verify_reasons"] = sorted(set(reasons))
            audit_rows.append(
                AuditEvent(
                    id=uuid.uuid4(),
                    action="chat.claim_unverified",
                    site_id_historical=site_id,
                    payload={
                        "claim": item.get("claim"),
                        "reasons": item["verify_reasons"],
                        "context_fingerprint": context_fingerprint,
                        "evidence_refs": refs,
                    },
                )
            )
        else:
            item["verify"] = "verified"
            verified_count += 1
        annotated.append(item)

    for row in audit_rows:
        db.add(row)
    db.flush()

    if not annotated:
        return "unverified", annotated
    if verified_count == len(annotated):
        return "verified", annotated
    if verified_count == 0:
        return "unverified", annotated
    return "partial", annotated


__all__ = [
    "RECOMPUTE_DEVIATION",
    "parse_model_output",
    "validate_claims_schema",
    "verify_claims",
]
