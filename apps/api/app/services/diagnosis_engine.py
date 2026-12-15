"""Diagnosis rule engine — registry, gates, A6 isolation, supersede (Task 5)."""

from __future__ import annotations

import hashlib
import logging
import uuid
from typing import Any, Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import DiagnosisFinding, DiagnosisRun
from app.services.rules_base import (
    CAUSAL_LAYER_MAX,
    CAUSAL_LAYER_MIN,
    DiagnosisRule,
    FindingSpec,
    RuleContext,
)

log = logging.getLogger("app.services.diagnosis_engine")


class EvidenceRefError(ValueError):
    """Finding evidence refs cannot be located in the frozen snapshot (B4)."""


def compute_finding_identity_hash(
    *,
    site_id: uuid.UUID | str,
    rule_id: str,
    subject: str,
    scope: str,
) -> str:
    """sha256(site + rule + page/query subject + scope) — dictionary §8."""
    payload = f"{site_id}:{rule_id}:{subject}:{scope}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _resolve_path(root: Any, path: str) -> Any:
    cur: Any = root
    for part in path.split("."):
        if cur is None:
            raise KeyError(path)
        if isinstance(cur, dict):
            if part not in cur:
                raise KeyError(path)
            cur = cur[part]
        else:
            raise KeyError(path)
    return cur


def evidence_refs_resolvable(
    *, snapshot: dict[str, Any], evidence: dict[str, Any]
) -> bool:
    """True when every ``evidence['refs']`` dotted path exists in snapshot."""
    refs = evidence.get("refs")
    if refs is None:
        return True
    if not isinstance(refs, (list, tuple)):
        return False
    for ref in refs:
        if not isinstance(ref, str) or not ref:
            return False
        try:
            _resolve_path(snapshot, ref)
        except KeyError:
            return False
    return True


def _validate_causal_layer(layer: int, *, rule_id: str) -> None:
    if not (CAUSAL_LAYER_MIN <= int(layer) <= CAUSAL_LAYER_MAX):
        raise ValueError(
            f"causal_layer must be in {CAUSAL_LAYER_MIN}..{CAUSAL_LAYER_MAX} "
            f"for rule {rule_id}, got {layer}"
        )


def _gate_blocked_reason(
    *, gate: str | None, snapshot: dict[str, Any]
) -> str | None:
    """Return blocked_reason when data_quality_gate fails; else None.

    ``gate`` may be a single availability key (e.g. ``crawl``) or a
    comma-separated list (e.g. ``crawl,gsc``). Keys must exist under
    ``snapshot.availability`` — missing keys fail closed as blocked
    (reason ``{key}_unavailable``), never silent-pass.
    """
    if not gate:
        return None
    availability = snapshot.get("availability") or {}
    keys = [part.strip() for part in str(gate).split(",") if part.strip()]
    for key in keys:
        block = availability.get(key)
        if not isinstance(block, dict):
            return f"{key}_unavailable"
        if block.get("available") is False:
            return block.get("reason") or f"{key}_unavailable"
    return None


def _insufficient_finding(
    *,
    rule: DiagnosisRule,
    ctx: RuleContext,
    sample_size: int,
) -> FindingSpec:
    identity = compute_finding_identity_hash(
        site_id=ctx.run.site_id,
        rule_id=rule.spec.rule_id,
        subject="insufficient_data",
        scope="rule",
    )
    return FindingSpec(
        finding_identity_hash=identity,
        rule_id=rule.spec.rule_id,
        causal_layer=rule.spec.causal_layer,
        severity="low",
        title=f"风险信号：{rule.spec.rule_id} 样本量不足",
        detail=(
            f"可能存在的问题：候选样本 {sample_size} "
            f"< minimum_sample {rule.spec.minimum_sample}，暂不输出结论。"
        ),
        evidence={
            "refs": [],
            "sample_size": sample_size,
            "minimum_sample": rule.spec.minimum_sample,
        },
        status="insufficient_data",
    )


def _blocked_finding(
    *,
    rule: DiagnosisRule,
    ctx: RuleContext,
    reason: str,
) -> FindingSpec:
    gate = rule.spec.data_quality_gate or "unknown"
    identity = compute_finding_identity_hash(
        site_id=ctx.run.site_id,
        rule_id=rule.spec.rule_id,
        subject=reason,
        scope="gate",
    )
    refs: list[str] = []
    if gate:
        avail_path = f"availability.{gate}"
        try:
            _resolve_path(ctx.snapshot, avail_path)
            refs.append(avail_path)
        except KeyError:
            pass
    return FindingSpec(
        finding_identity_hash=identity,
        rule_id=rule.spec.rule_id,
        causal_layer=rule.spec.causal_layer,
        severity="medium",
        title=f"风险信号：{rule.spec.rule_id} 数据门禁未通过",
        detail=f"可能存在的问题：数据源门禁失败（{reason}），暂不输出业务误报。",
        evidence={"refs": refs, "gate": gate, "reason": reason},
        status="blocked",
        blocked_reason=reason,
    )


class DiagnosisEngine:
    """Rule registry + executor over a frozen evidence snapshot.

    Implements RuleEngine protocol (``evaluate(run=, snapshot=)``). Rule
    exceptions are isolated (matrix A6): other rules still emit findings and
    ``last_rule_errors`` is populated for the caller to record on the run.
    """

    def __init__(
        self,
        *,
        rules: Sequence[DiagnosisRule],
        config_json: dict[str, Any] | None = None,
    ) -> None:
        self._rules = list(rules)
        self._config_json = dict(config_json or {})
        self.last_rule_errors: dict[str, str] = {}

    def evaluate(
        self, *, run: DiagnosisRun, snapshot: dict[str, Any]
    ) -> Sequence[FindingSpec]:
        self.last_rule_errors = {}
        ctx = RuleContext(run=run, snapshot=snapshot, config_json=self._config_json)
        out: list[FindingSpec] = []

        for rule in self._rules:
            rule_id = rule.spec.rule_id
            if not ctx.rule_enabled(rule_id):
                continue
            _validate_causal_layer(rule.spec.causal_layer, rule_id=rule_id)

            try:
                blocked_reason = _gate_blocked_reason(
                    gate=rule.spec.data_quality_gate, snapshot=snapshot
                )
                if blocked_reason is not None:
                    finding = _blocked_finding(
                        rule=rule, ctx=ctx, reason=blocked_reason
                    )
                    _validate_causal_layer(finding.causal_layer, rule_id=rule_id)
                    out.append(finding)
                    continue

                sample_size = int(rule.candidate_count(ctx))
                if sample_size < int(rule.spec.minimum_sample):
                    finding = _insufficient_finding(
                        rule=rule, ctx=ctx, sample_size=sample_size
                    )
                    _validate_causal_layer(finding.causal_layer, rule_id=rule_id)
                    out.append(finding)
                    continue

                produced = list(rule.evaluate(ctx))
            except Exception as exc:  # noqa: BLE001 — A6: isolate rule failures
                msg = f"{type(exc).__name__}: {exc}"
                self.last_rule_errors[rule_id] = msg
                log.exception("diagnosis rule %s failed: %s", rule_id, msg)
                continue

            for finding in produced:
                _validate_causal_layer(finding.causal_layer, rule_id=finding.rule_id)
                out.append(finding)

        return out

    def format_last_error(self) -> str | None:
        if not self.last_rule_errors:
            return None
        parts = [f"{rid}:{err}" for rid, err in sorted(self.last_rule_errors.items())]
        return "rule_error:" + ";".join(parts)


def supersede_open_findings(
    db: Session,
    *,
    site_id: uuid.UUID,
    new_run_id: uuid.UUID,
    identity_hashes: Sequence[str],
) -> int:
    """Mark prior open findings with matching identities as superseded."""
    if not identity_hashes:
        return 0
    rows = list(
        db.scalars(
            select(DiagnosisFinding).where(
                DiagnosisFinding.site_id == site_id,
                DiagnosisFinding.status == "open",
                DiagnosisFinding.run_id != new_run_id,
                DiagnosisFinding.finding_identity_hash.in_(list(identity_hashes)),
            )
        ).all()
    )
    for row in rows:
        row.status = "superseded"
        row.superseded_by_run_id = new_run_id
    if rows:
        db.flush()
    return len(rows)


def persist_engine_findings(
    db: Session,
    *,
    run: DiagnosisRun,
    findings: Sequence[FindingSpec],
    snapshot: dict[str, Any] | None = None,
) -> list[DiagnosisFinding]:
    """Insert findings for ``run`` and supersede prior open matches by identity.

    Validates evidence refs against the frozen snapshot when provided (B4).
    """
    snap = snapshot
    if snap is None and run.evidence_snapshot_json is not None:
        snap = dict(run.evidence_snapshot_json)

    for spec in findings:
        _validate_causal_layer(spec.causal_layer, rule_id=spec.rule_id)
        if snap is not None and not evidence_refs_resolvable(
            snapshot=snap, evidence=spec.evidence
        ):
            raise EvidenceRefError(
                f"evidence refs not resolvable in snapshot for rule {spec.rule_id}: "
                f"{spec.evidence.get('refs')!r}"
            )

    created: list[DiagnosisFinding] = []
    for spec in findings:
        exists = db.scalar(
            select(DiagnosisFinding.id).where(
                DiagnosisFinding.run_id == run.id,
                DiagnosisFinding.finding_identity_hash == spec.finding_identity_hash,
            )
        )
        if exists is not None:
            continue
        row = DiagnosisFinding(
            id=uuid.uuid4(),
            run_id=run.id,
            site_id=run.site_id,
            finding_identity_hash=spec.finding_identity_hash,
            rule_id=spec.rule_id,
            causal_layer=spec.causal_layer,
            severity=spec.severity,
            title=spec.title,
            detail=spec.detail,
            evidence=spec.evidence,
            status=spec.status,
            blocked_reason=spec.blocked_reason,
            rule_config_version_id=run.config_version_id,
            ruleset_version=run.ruleset_version,
        )
        db.add(row)
        created.append(row)
    db.flush()

    identity_hashes = [f.finding_identity_hash for f in findings if f.status == "open"]
    supersede_open_findings(
        db,
        site_id=run.site_id,
        new_run_id=run.id,
        identity_hashes=identity_hashes,
    )
    return created


__all__ = [
    "DiagnosisEngine",
    "EvidenceRefError",
    "compute_finding_identity_hash",
    "evidence_refs_resolvable",
    "persist_engine_findings",
    "supersede_open_findings",
]
