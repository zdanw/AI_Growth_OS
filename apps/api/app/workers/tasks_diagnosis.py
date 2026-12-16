"""Diagnosis ARQ worker: lease claim, fencing, evidence snapshot, rule stub (Task 4)."""

from __future__ import annotations

import hashlib
import logging
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Protocol, Sequence

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.db import get_session_factory
from app.models import DiagnosisFinding, DiagnosisRuleConfigVersion, DiagnosisRun, Site
from app.services.evidence_builder import EvidenceBuildError, build_evidence_snapshot
from app.services.rules_base import FindingSpec
from app.services.site_time import site_yesterday
from app.workers.site_guard import site_missing

LEASE_SECONDS = 60
_NON_TERMINAL = frozenset({"queued", "running"})
_TERMINAL = frozenset({"complete", "failed"})

log = logging.getLogger("app.workers.diagnosis")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def backoff_seconds(attempt_count: int) -> int:
    """Exponential backoff capped at 300s (same curve as value_recompute)."""
    return min(300, 2 ** max(attempt_count, 0))


class _FenceLost(Exception):
    """Lease token no longer owns the run; abort nested write."""


class DiagnosisRunningError(Exception):
    """Site already has a non-terminal diagnosis run (HTTP 409 diagnosis_running)."""

    code = "diagnosis_running"

    def __init__(self, message: str = "diagnosis_running") -> None:
        super().__init__(message)


class RuleEngine(Protocol):
    def evaluate(
        self, *, run: DiagnosisRun, snapshot: dict[str, Any]
    ) -> Sequence[FindingSpec]: ...


class StubRuleEngine:
    """No R1–R3 bodies — emits data-gate findings from snapshot.availability."""

    def evaluate(
        self, *, run: DiagnosisRun, snapshot: dict[str, Any]
    ) -> Sequence[FindingSpec]:
        findings: list[FindingSpec] = []
        availability = snapshot.get("availability") or {}
        lpv = availability.get("lpv") or {}
        if lpv.get("available") is False:
            reason = lpv.get("reason") or "insufficient_data"
            identity = hashlib.sha256(
                f"{run.site_id}:GATE-LPV:{reason}".encode()
            ).hexdigest()
            if reason == "lpv_stale":
                findings.append(
                    FindingSpec(
                        finding_identity_hash=identity,
                        rule_id="GATE-LPV",
                        causal_layer=6,
                        severity="medium",
                        title="LPV head stale",
                        detail="LPV-dependent rules blocked until head is fresh",
                        evidence={"availability": lpv},
                        status="blocked",
                        blocked_reason="lpv_stale",
                    )
                )
            else:
                findings.append(
                    FindingSpec(
                        finding_identity_hash=identity,
                        rule_id="GATE-LPV",
                        causal_layer=6,
                        severity="medium",
                        title="LPV data unavailable",
                        detail=f"LPV unavailable: {reason}",
                        evidence={"availability": lpv},
                        status="insufficient_data",
                    )
                )
        return findings


def create_diagnosis_run(
    db: Session,
    *,
    site_id: uuid.UUID,
    config_version_id: uuid.UUID,
    ruleset_version: str,
    created_by: uuid.UUID | None = None,
) -> DiagnosisRun:
    """Insert a queued run; reject if site already has a non-terminal run."""
    existing = db.scalar(
        select(DiagnosisRun.id).where(
            DiagnosisRun.site_id == site_id,
            DiagnosisRun.status.in_(list(_NON_TERMINAL)),
        )
    )
    if existing is not None:
        raise DiagnosisRunningError("diagnosis_running")

    run = DiagnosisRun(
        id=uuid.uuid4(),
        site_id=site_id,
        status="queued",
        triggered_by="manual",
        created_by=created_by,
        config_version_id=config_version_id,
        ruleset_version=ruleset_version,
        payload_version=1,
    )
    db.add(run)
    db.flush()
    return run


def mark_enqueue_failed(
    db: Session, run: DiagnosisRun, *, now: datetime | None = None
) -> None:
    ts = now or _now()
    run.status = "failed"
    run.last_error = "enqueue_failed"
    run.completed_at = ts
    run.lease_owner = None
    run.lease_token = None
    run.lease_until = None
    db.flush()


def create_and_queue_diagnosis_run(
    db: Session,
    *,
    site_id: uuid.UUID,
    config_version_id: uuid.UUID,
    ruleset_version: str,
    enqueue: Callable[[str], str],
    created_by: uuid.UUID | None = None,
    now: datetime | None = None,
) -> DiagnosisRun:
    """Create run then enqueue; on enqueue failure mark ``failed(enqueue_failed)`` (A5)."""
    run = create_diagnosis_run(
        db,
        site_id=site_id,
        config_version_id=config_version_id,
        ruleset_version=ruleset_version,
        created_by=created_by,
    )
    db.flush()
    try:
        enqueue(str(run.id))
    except Exception:
        mark_enqueue_failed(db, run, now=now)
        raise
    return run


def claim_diagnosis_lease(
    db: Session,
    *,
    run_id: uuid.UUID,
    owner: str,
    now: datetime | None = None,
    lease_seconds: int = LEASE_SECONDS,
) -> DiagnosisRun | None:
    """Conditional UPDATE claim — at most one winner under concurrency (A1)."""
    ts = now or _now()
    token = uuid.uuid4()
    until = ts + timedelta(seconds=lease_seconds)

    result = db.execute(
        text(
            """
            UPDATE diagnosis_runs
            SET
              status = 'running',
              lease_owner = :owner,
              lease_token = :token,
              lease_until = :until,
              started_at = COALESCE(started_at, :now),
              attempt_count = CASE
                WHEN status = 'running' THEN attempt_count + 1
                ELSE attempt_count
              END,
              next_attempt_at = NULL
            WHERE id = :run_id
              AND (
                (
                  status = 'queued'
                  AND (next_attempt_at IS NULL OR next_attempt_at <= :now)
                )
                OR (
                  status = 'running'
                  AND lease_until IS NOT NULL
                  AND lease_until < :now
                  AND attempt_count < max_attempts
                  AND (next_attempt_at IS NULL OR next_attempt_at <= :now)
                )
              )
            RETURNING id
            """
        ),
        {
            "run_id": run_id,
            "owner": owner,
            "token": token,
            "until": until,
            "now": ts,
        },
    )
    row = result.first()
    if row is None:
        return None
    db.expire_all()
    claimed = db.get(DiagnosisRun, run_id)
    return claimed


def _lease_owned_row(
    db: Session, *, run_id: uuid.UUID, lease_token: uuid.UUID
) -> Any | None:
    """SQL fence check (avoids stale ORM identity-map reads)."""
    return db.execute(
        text(
            """
            SELECT site_id, config_version_id, ruleset_version
            FROM diagnosis_runs
            WHERE id = :run_id
              AND lease_token = :token
              AND status = 'running'
            """
        ),
        {"run_id": run_id, "token": lease_token},
    ).first()


def persist_findings_fenced(
    db: Session,
    *,
    run_id: uuid.UUID,
    lease_token: uuid.UUID,
    findings: Sequence[FindingSpec],
) -> str:
    """Write findings under a savepoint; confirm lease_token before nested commit.

    If the lease is lost mid-write, the savepoint rolls back — findings never
    escape to the outer transaction (A3 / review fencing).
    """
    owned = _lease_owned_row(db, run_id=run_id, lease_token=lease_token)
    if owned is None:
        return "fenced" if db.get(DiagnosisRun, run_id) is not None else "missing"

    try:
        with db.begin_nested():
            for spec in findings:
                exists = db.scalar(
                    select(DiagnosisFinding.id).where(
                        DiagnosisFinding.run_id == run_id,
                        DiagnosisFinding.finding_identity_hash
                        == spec.finding_identity_hash,
                    )
                )
                if exists is not None:
                    continue
                db.add(
                    DiagnosisFinding(
                        id=uuid.uuid4(),
                        run_id=run_id,
                        site_id=owned.site_id,
                        finding_identity_hash=spec.finding_identity_hash,
                        rule_id=spec.rule_id,
                        causal_layer=spec.causal_layer,
                        severity=spec.severity,
                        title=spec.title,
                        detail=spec.detail,
                        evidence=spec.evidence,
                        status=spec.status,
                        blocked_reason=spec.blocked_reason,
                        rule_config_version_id=owned.config_version_id,
                        ruleset_version=owned.ruleset_version,
                    )
                )
            db.flush()
            still = db.execute(
                text(
                    """
                    SELECT 1
                    FROM diagnosis_runs
                    WHERE id = :run_id
                      AND lease_token = :token
                      AND status = 'running'
                    FOR UPDATE
                    """
                ),
                {"run_id": run_id, "token": lease_token},
            ).first()
            if still is None:
                raise _FenceLost()
    except _FenceLost:
        return "fenced"
    return "ok"


def mark_diagnosis_retryable(
    db: Session,
    *,
    run_id: uuid.UUID,
    lease_token: uuid.UUID,
    error: str,
    now: datetime | None = None,
) -> str:
    """Recoverable failure under fence: requeue with next_attempt_at or fail out."""
    ts = now or _now()
    locked = db.execute(
        text(
            """
            SELECT attempt_count, max_attempts
            FROM diagnosis_runs
            WHERE id = :run_id
              AND lease_token = :token
              AND status = 'running'
            FOR UPDATE
            """
        ),
        {"run_id": run_id, "token": lease_token},
    ).first()
    if locked is None:
        existing = db.get(DiagnosisRun, run_id)
        return "missing" if existing is None else "fenced"

    new_attempt = int(locked.attempt_count) + 1
    if new_attempt >= int(locked.max_attempts):
        db.execute(
            text(
                """
                UPDATE diagnosis_runs
                SET
                  attempt_count = :attempt,
                  status = 'failed',
                  last_error = :error,
                  completed_at = :now,
                  lease_owner = NULL,
                  lease_token = NULL,
                  lease_until = NULL,
                  next_attempt_at = NULL
                WHERE id = :run_id AND lease_token = :token AND status = 'running'
                """
            ),
            {
                "run_id": run_id,
                "token": lease_token,
                "attempt": new_attempt,
                "error": error,
                "now": ts,
            },
        )
        db.expire_all()
        return "failed"

    delay = backoff_seconds(new_attempt)
    db.execute(
        text(
            """
            UPDATE diagnosis_runs
            SET
              attempt_count = :attempt,
              status = 'queued',
              last_error = :error,
              lease_owner = NULL,
              lease_token = NULL,
              lease_until = NULL,
              next_attempt_at = :now + (:backoff * interval '1 second')
            WHERE id = :run_id AND lease_token = :token AND status = 'running'
            """
        ),
        {
            "run_id": run_id,
            "token": lease_token,
            "attempt": new_attempt,
            "error": error,
            "now": ts,
            "backoff": delay,
        },
    )
    db.expire_all()
    return "requeued"


def sweep_diagnosis_leases(
    db: Session,
    *,
    now: datetime | None = None,
    enqueue: Callable[[str], str] | None = None,
) -> dict[str, int]:
    """Recover expired diagnosis leases or dead-letter when max_attempts exceeded.

    Intended for cron ``diagnosis_lease_sweeper`` (60s) and tests.
    """
    ts = now or _now()
    stats = {"failed": 0, "requeued": 0}
    expired = list(
        db.scalars(
            select(DiagnosisRun)
            .where(
                DiagnosisRun.status == "running",
                DiagnosisRun.lease_until.is_not(None),
                DiagnosisRun.lease_until < ts,
            )
            .with_for_update(skip_locked=True)
        ).all()
    )
    for run in expired:
        if int(run.attempt_count) >= int(run.max_attempts):
            run.status = "failed"
            run.last_error = "max_attempts_exceeded"
            run.completed_at = ts
            run.lease_owner = None
            run.lease_token = None
            run.lease_until = None
            run.next_attempt_at = None
            stats["failed"] += 1
            continue

        new_attempt = int(run.attempt_count) + 1
        run.attempt_count = new_attempt
        run.status = "queued"
        run.last_error = "lease_expired"
        run.lease_owner = None
        run.lease_token = None
        run.lease_until = None
        run.next_attempt_at = ts + timedelta(seconds=backoff_seconds(new_attempt))
        stats["requeued"] += 1
        if enqueue is not None:
            try:
                enqueue(str(run.id))
            except Exception:
                log.exception(
                    "diagnosis_lease_sweeper enqueue failed run_id=%s", run.id
                )
    db.flush()
    return stats


def finalize_diagnosis_run(
    db: Session,
    *,
    run_id: uuid.UUID,
    lease_token: uuid.UUID,
    status: str,
    now: datetime | None = None,
    last_error: str | None = None,
    evidence_snapshot: dict[str, Any] | None = None,
    input_fingerprint: str | None = None,
    page_value_snapshot_id: uuid.UUID | None = None,
) -> str:
    """Finalize only when lease_token matches (fencing). Returns ok|fenced|missing."""
    if status not in _TERMINAL:
        raise ValueError(f"invalid terminal status: {status!r}")
    ts = now or _now()

    # Write-once snapshot via COALESCE — trigger rejects overwrite if already set.
    params: dict[str, Any] = {
        "run_id": run_id,
        "token": lease_token,
        "status": status,
        "now": ts,
        "last_error": last_error,
        "input_fingerprint": input_fingerprint,
        "page_value_snapshot_id": page_value_snapshot_id,
    }
    snapshot_sql = "evidence_snapshot_json"
    if evidence_snapshot is not None:
        import json

        params["snapshot"] = json.dumps(evidence_snapshot)
        snapshot_sql = (
            "CASE WHEN evidence_snapshot_json IS NULL "
            "THEN CAST(:snapshot AS jsonb) ELSE evidence_snapshot_json END"
        )

    result = db.execute(
        text(
            f"""
            UPDATE diagnosis_runs
            SET
              status = :status,
              completed_at = :now,
              last_error = :last_error,
              lease_owner = NULL,
              lease_token = NULL,
              lease_until = NULL,
              evidence_snapshot_json = {snapshot_sql},
              input_fingerprint = COALESCE(input_fingerprint, :input_fingerprint),
              page_value_snapshot_id = COALESCE(
                page_value_snapshot_id, :page_value_snapshot_id
              )
            WHERE id = :run_id
              AND lease_token = :token
              AND status = 'running'
            RETURNING id
            """
        ),
        params,
    )
    if result.first() is None:
        existing = db.get(DiagnosisRun, run_id)
        return "missing" if existing is None else "fenced"
    db.expire_all()
    return "ok"


def write_evidence_snapshot_fenced(
    db: Session,
    *,
    run_id: uuid.UUID,
    lease_token: uuid.UUID,
    snapshot: dict[str, Any],
    input_fingerprint: str | None = None,
    page_value_snapshot_id: uuid.UUID | None = None,
) -> str:
    """Write-once evidence snapshot under lease fence."""
    import json

    result = db.execute(
        text(
            """
            UPDATE diagnosis_runs
            SET
              evidence_snapshot_json = CAST(:snapshot AS jsonb),
              input_fingerprint = COALESCE(input_fingerprint, :input_fingerprint),
              page_value_snapshot_id = COALESCE(
                page_value_snapshot_id, :page_value_snapshot_id
              )
            WHERE id = :run_id
              AND lease_token = :token
              AND status = 'running'
              AND evidence_snapshot_json IS NULL
            RETURNING id
            """
        ),
        {
            "run_id": run_id,
            "token": lease_token,
            "snapshot": json.dumps(snapshot),
            "input_fingerprint": input_fingerprint,
            "page_value_snapshot_id": page_value_snapshot_id,
        },
    )
    if result.first() is None:
        run = db.get(DiagnosisRun, run_id)
        if run is None:
            return "missing"
        if run.lease_token != lease_token or run.status != "running":
            return "fenced"
        # Already written (idempotent re-entry) — ok if same fence holds.
        if run.evidence_snapshot_json is not None:
            return "ok"
        return "fenced"
    db.expire_all()
    return "ok"


def run_diagnosis_job(
    db: Session,
    *,
    run_id: uuid.UUID,
    owner: str,
    lease_token: uuid.UUID,
    rule_engine: RuleEngine | None = None,
    evidence_snapshot: dict[str, Any] | None = None,
    data_through_date: date | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Process a leased diagnosis run through evidence → rules → findings → complete."""
    ts = now or _now()
    engine = rule_engine or StubRuleEngine()

    run = db.get(DiagnosisRun, run_id)
    if run is None:
        return {"status": "missing", "run_id": str(run_id)}
    if run.status in _TERMINAL:
        return {"status": run.status, "noop": True, "run_id": str(run_id)}
    if run.lease_token != lease_token or run.lease_owner != owner:
        return {"status": "fenced", "run_id": str(run_id)}

    if site_missing(db, run.site_id):
        finalize_diagnosis_run(
            db,
            run_id=run_id,
            lease_token=lease_token,
            status="failed",
            now=ts,
            last_error="site_deleted",
        )
        return {"status": "failed", "reason": "site_deleted", "run_id": str(run_id)}

    snapshot = evidence_snapshot
    if snapshot is None:
        if run.evidence_snapshot_json is not None:
            snapshot = dict(run.evidence_snapshot_json)
        else:
            site = db.get(Site, run.site_id)
            cfg = db.get(DiagnosisRuleConfigVersion, run.config_version_id)
            if site is None or cfg is None:
                finalize_diagnosis_run(
                    db,
                    run_id=run_id,
                    lease_token=lease_token,
                    status="failed",
                    now=ts,
                    last_error="config_missing",
                )
                return {
                    "status": "failed",
                    "reason": "config_missing",
                    "run_id": str(run_id),
                }
            through = data_through_date or site_yesterday(site.timezone, now=ts)
            try:
                snapshot = build_evidence_snapshot(
                    db,
                    site_id=run.site_id,
                    data_through_date=through,
                    diagnosed_at=ts,
                    ruleset_version=run.ruleset_version,
                    diagnosis_rule_config_version=cfg.version,
                )
            except EvidenceBuildError as exc:
                finalize_diagnosis_run(
                    db,
                    run_id=run_id,
                    lease_token=lease_token,
                    status="failed",
                    now=ts,
                    last_error=exc.reason,
                )
                return {
                    "status": "failed",
                    "reason": exc.reason,
                    "run_id": str(run_id),
                }

    page_snap_id = None
    raw_page = snapshot.get("page_value_snapshot_id")
    if raw_page:
        page_snap_id = uuid.UUID(str(raw_page))
    fp = snapshot.get("input_fingerprint")
    if isinstance(fp, str):
        input_fp: str | None = fp
    else:
        input_fp = None

    if run.evidence_snapshot_json is None:
        wrote = write_evidence_snapshot_fenced(
            db,
            run_id=run_id,
            lease_token=lease_token,
            snapshot=snapshot,
            input_fingerprint=input_fp,
            page_value_snapshot_id=page_snap_id,
        )
        if wrote == "fenced":
            return {"status": "fenced", "run_id": str(run_id)}
        if wrote == "missing":
            return {"status": "missing", "run_id": str(run_id)}
        db.refresh(run)

    findings = list(engine.evaluate(run=run, snapshot=snapshot))
    # A6: rule-level errors recorded on run.last_error; run still completes.
    rule_last_error: str | None = None
    format_err = getattr(engine, "format_last_error", None)
    if callable(format_err):
        rule_last_error = format_err()

    persisted = persist_findings_fenced(
        db, run_id=run_id, lease_token=lease_token, findings=findings
    )
    if persisted == "fenced":
        return {"status": "fenced", "run_id": str(run_id)}

    # Supersede prior open findings that share identity with new open ones (§8).
    from app.services.diagnosis_engine import supersede_open_findings

    open_hashes = [f.finding_identity_hash for f in findings if f.status == "open"]
    if open_hashes and _lease_owned_row(
        db, run_id=run_id, lease_token=lease_token
    ) is not None:
        supersede_open_findings(
            db,
            site_id=run.site_id,
            new_run_id=run_id,
            identity_hashes=open_hashes,
        )

    fin = finalize_diagnosis_run(
        db,
        run_id=run_id,
        lease_token=lease_token,
        status="complete",
        now=ts,
        last_error=rule_last_error,
    )
    if fin == "fenced":
        return {"status": "fenced", "run_id": str(run_id)}
    return {
        "status": "complete",
        "run_id": str(run_id),
        "finding_count": len(findings),
    }


def _build_rule_engine(db: Session, run: DiagnosisRun) -> RuleEngine:
    """Wire the real rule registry for production runs (Task 5 engine).

    StubRuleEngine 仅是占位默认值；生产 run 必须用真实 DiagnosisEngine，
    规则阈值读 run 所钉的 config 版本。
    """
    from app.models import DiagnosisRuleConfigVersion
    from app.services.diagnosis_engine import DiagnosisEngine
    from app.services.rules_backlinks import register_r4_rules
    from app.services.rules_content import register_r3_rules
    from app.services.rules_keywords import register_r2_rules
    from app.services.rules_tech import register_r1_rules

    registry: dict[str, Any] = {}
    register_r1_rules(registry)
    register_r2_rules(registry)
    register_r3_rules(registry)
    register_r4_rules(registry)

    cfg = db.get(DiagnosisRuleConfigVersion, run.config_version_id)
    config_json = dict(cfg.config_json or {}) if cfg is not None else {}
    return DiagnosisEngine(rules=list(registry.values()), config_json=config_json)


async def diagnosis_job(ctx: dict[str, Any], run_id: str) -> dict[str, Any]:
    """ARQ entry: claim lease then run diagnosis."""
    owner = str(ctx.get("job_id") or ctx.get("worker_id") or f"arq:{uuid.uuid4()}")
    factory = get_session_factory()
    with factory() as db:
        claimed = claim_diagnosis_lease(db, run_id=uuid.UUID(run_id), owner=owner)
        if claimed is None:
            db.rollback()
            return {"status": "not_claimed", "run_id": run_id}
        token = claimed.lease_token
        assert token is not None
        db.commit()
        try:
            result = run_diagnosis_job(
                db,
                run_id=uuid.UUID(run_id),
                owner=owner,
                lease_token=token,
                rule_engine=_build_rule_engine(db, claimed),
            )
            # Never commit findings/state written under a lost fence.
            if result.get("status") in {"fenced", "missing"}:
                db.rollback()
            else:
                db.commit()
            if result.get("status") == "complete":
                # §7: run complete → independent async orchestration wake.
                # Best-effort: enqueue failure never alters the run terminal state.
                await _wake_manager_orchestration(db, run_id)
            return result
        except Exception:
            db.rollback()
            raise


async def _wake_manager_orchestration(db: Session, run_id: uuid.UUID) -> None:
    from app.services.audit import record_audit_event
    from app.workers.enqueue import enqueue_manager_job

    try:
        await enqueue_manager_job(run_id=str(run_id))
    except Exception as exc:  # noqa: BLE001 — 解耦：失败仅审计，不影响诊断终态
        db.rollback()
        record_audit_event(
            db,
            action="agent.orchestration_failed",
            site_id_historical=None,
            payload={
                "run_id": str(run_id),
                "error": f"enqueue_failed:{type(exc).__name__}",
            },
        )
        db.commit()


async def diagnosis_lease_sweeper_job(ctx: dict[str, Any]) -> dict[str, int]:
    """ARQ cron: recover expired leases or fail exhausted attempts."""
    from app.workers.enqueue import enqueue_diagnosis_job

    factory = get_session_factory()
    wake_ids: list[str] = []
    with factory() as db:
        stats = sweep_diagnosis_leases(
            db, enqueue=lambda rid: wake_ids.append(rid) or rid
        )
        db.commit()
    for rid in wake_ids:
        try:
            await enqueue_diagnosis_job(run_id=rid)
        except Exception:
            log.exception("diagnosis_lease_sweeper enqueue failed run_id=%s", rid)
    return stats


__all__ = [
    "DiagnosisRunningError",
    "FindingSpec",
    "RuleEngine",
    "StubRuleEngine",
    "backoff_seconds",
    "claim_diagnosis_lease",
    "create_and_queue_diagnosis_run",
    "create_diagnosis_run",
    "diagnosis_job",
    "diagnosis_lease_sweeper_job",
    "finalize_diagnosis_run",
    "mark_diagnosis_retryable",
    "mark_enqueue_failed",
    "persist_findings_fenced",
    "run_diagnosis_job",
    "sweep_diagnosis_leases",
    "write_evidence_snapshot_fenced",
]
