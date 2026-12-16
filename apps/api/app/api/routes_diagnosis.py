"""Diagnosis endpoints — OPENAPI_PHASE2 §1 (run trigger/list/detail, finding
acknowledge/dismiss) + §2 slice: suggestion generation (Task 11) + §5: rule
config versions (list/detail/create draft/publish).

`POST /diagnosis/runs` enqueues with **no** whole-run head_stale 409: LPV-dependent
rules emit `blocked(lpv_stale)` findings and the run can still complete (§冻结门禁).
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.api.errors import api_error
from app.api.rate_limit import (
    DIAGNOSIS_RUNS_PER_SITE_PER_HOUR,
    RULE_CONFIGS_PER_SITE_PER_HOUR,
    check_rate_limit,
)
from app.db import get_db
from app.models import (
    DiagnosisFinding,
    DiagnosisRuleConfigVersion,
    DiagnosisRun,
    Site,
    User,
)
from app.services import agent_orchestrator
from app.services.audit import record_audit_event

router = APIRouter(prefix="/sites/{site_id}", tags=["diagnosis"])

SUPPORTED_TASK_TYPES = ("suggestion_brief", "content_update_plan", "observation_checklist")

# 规则代码语义版本（AI_DIAGNOSIS_RULES：规则公式变更必须升位；站点阈值走 config version）
CURRENT_RULESET_VERSION = "phase3-r6-geo-v1"

_SEVERITY_RANK = {"high": 3, "medium": 2, "low": 1}


class SuggestionRequest(BaseModel):
    task_type: str = Field(default="suggestion_brief")


class SuggestionAccepted(BaseModel):
    site_id: uuid.UUID
    finding_id: uuid.UUID
    task_id: uuid.UUID
    generation_status: str


class RunCreatedOut(BaseModel):
    site_id: uuid.UUID
    run_id: uuid.UUID
    status: str


class RunListItemOut(BaseModel):
    id: uuid.UUID
    site_id: uuid.UUID
    status: str
    created_at: object
    completed_at: object | None
    ruleset_version: str
    config_version: uuid.UUID
    finding_counts: dict[str, int]


class RunListOut(BaseModel):
    site_id: uuid.UUID
    items: list[RunListItemOut]
    next_cursor: str | None


class EvidenceReadonlyOut(BaseModel):
    """只读证据视图——不回原始 snapshot_json（OPENAPI §1）。"""

    fingerprint: str | None
    versions: list | dict | None


class FindingOut(BaseModel):
    id: uuid.UUID
    rule_id: str
    causal_layer: int
    severity: str
    title: str
    detail: str
    evidence: dict
    status: str
    blocked_reason: str | None
    rule_disabled: bool


class RunDetailOut(BaseModel):
    id: uuid.UUID
    site_id: uuid.UUID
    status: str
    created_at: object
    started_at: object | None
    completed_at: object | None
    ruleset_version: str
    config_version: uuid.UUID
    last_error: str | None
    evidence_readonly: EvidenceReadonlyOut
    findings: list[FindingOut]


class FindingActionOut(BaseModel):
    site_id: uuid.UUID
    finding_id: uuid.UUID
    status: str


def _get_site_or_404(db: Session, site_id: uuid.UUID) -> Site:
    site = db.get(Site, site_id)
    if site is None:
        raise api_error("not_found", "Site not found", 404)
    return site


def _finding_out(f: DiagnosisFinding) -> FindingOut:
    return FindingOut(
        id=f.id,
        rule_id=f.rule_id,
        causal_layer=f.causal_layer,
        severity=f.severity,
        title=f.title,
        detail=f.detail,
        evidence=f.evidence or {},
        status=f.status,
        blocked_reason=f.blocked_reason,
        rule_disabled=bool(f.rule_disabled),
    )


@router.post("/diagnosis/runs", response_model=RunCreatedOut, status_code=201)
async def trigger_diagnosis_run(
    site_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RunCreatedOut:
    _get_site_or_404(db, site_id)
    check_rate_limit(
        "diagnosis_runs",
        str(site_id),
        limit=DIAGNOSIS_RUNS_PER_SITE_PER_HOUR,
        window_seconds=3600,
    )
    config = db.scalar(
        select(DiagnosisRuleConfigVersion)
        .where(
            DiagnosisRuleConfigVersion.site_id == site_id,
            DiagnosisRuleConfigVersion.status == "published",
        )
        .order_by(DiagnosisRuleConfigVersion.version.desc())
        .limit(1)
    )
    if config is None:
        raise api_error("validation_error", "no published rule config for site", 422)

    from app.workers.tasks_diagnosis import (
        DiagnosisRunningError,
        create_diagnosis_run,
        mark_enqueue_failed,
    )

    try:
        run = create_diagnosis_run(
            db,
            site_id=site_id,
            config_version_id=config.id,
            ruleset_version=CURRENT_RULESET_VERSION,
            created_by=current_user.id,
        )
    except DiagnosisRunningError:
        raise api_error("diagnosis_running", "Site already has a non-terminal run", 409) from None
    db.commit()

    from app.workers.enqueue import enqueue_diagnosis_job

    try:
        await enqueue_diagnosis_job(run_id=str(run.id))
    except Exception:  # noqa: BLE001 — A5: 入队失败 → run failed(enqueue_failed)
        mark_enqueue_failed(db, run)
        db.commit()
        raise api_error("llm_unavailable", "Failed to enqueue diagnosis job", 503) from None

    return RunCreatedOut(site_id=site_id, run_id=run.id, status=run.status)


@router.get("/diagnosis/runs", response_model=RunListOut)
def list_diagnosis_runs(
    site_id: uuid.UUID,
    cursor: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RunListOut:
    if db.get(Site, site_id) is None:
        raise api_error("not_found", "Site not found", 404)

    stmt = (
        select(DiagnosisRun)
        .where(DiagnosisRun.site_id == site_id)
        .order_by(DiagnosisRun.created_at.desc(), DiagnosisRun.id.desc())
        .limit(limit + 1)
    )
    if cursor is not None:
        try:
            cursor_uuid = uuid.UUID(cursor)
        except ValueError as exc:
            raise api_error("validation_error", "Invalid cursor", 422) from exc
        cursor_run = db.get(DiagnosisRun, cursor_uuid)
        if cursor_run is None or cursor_run.site_id != site_id:
            raise api_error("validation_error", "Invalid cursor", 422)
        from sqlalchemy import tuple_

        stmt = stmt.where(
            tuple_(DiagnosisRun.created_at, DiagnosisRun.id)
            < tuple_(cursor_run.created_at, cursor_run.id)
        )

    rows = list(db.scalars(stmt).all())
    next_cursor: str | None = None
    if len(rows) > limit:
        rows = rows[:limit]
        next_cursor = str(rows[-1].id)

    counts: dict[uuid.UUID, dict[str, int]] = {}
    if rows:
        count_rows = db.execute(
            select(
                DiagnosisFinding.run_id,
                DiagnosisFinding.status,
                func.count(),
            )
            .where(DiagnosisFinding.run_id.in_([r.id for r in rows]))
            .group_by(DiagnosisFinding.run_id, DiagnosisFinding.status)
        ).all()
        for run_id, status, cnt in count_rows:
            counts.setdefault(run_id, {})[status] = int(cnt)

    return RunListOut(
        site_id=site_id,
        items=[
            RunListItemOut(
                id=r.id,
                site_id=r.site_id,
                status=r.status,
                created_at=r.created_at,
                completed_at=r.completed_at,
                ruleset_version=r.ruleset_version,
                config_version=r.config_version_id,
                finding_counts=counts.get(r.id, {}),
            )
            for r in rows
        ],
        next_cursor=next_cursor,
    )


@router.get("/diagnosis/runs/{run_id}", response_model=RunDetailOut)
def get_diagnosis_run(
    site_id: uuid.UUID,
    run_id: uuid.UUID,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RunDetailOut:
    if db.get(Site, site_id) is None:
        raise api_error("not_found", "Site not found", 404)
    run = db.get(DiagnosisRun, run_id)
    if run is None or run.site_id != site_id:  # 跨站 → 404（沿一期语义）
        raise api_error("not_found", "Run not found", 404)

    findings = list(
        db.scalars(
            select(DiagnosisFinding).where(DiagnosisFinding.run_id == run.id)
        ).all()
    )
    findings.sort(
        key=lambda f: (
            int(f.causal_layer),
            -_SEVERITY_RANK.get(f.severity, 0),
            f.created_at,
            str(f.id),
        )
    )

    snapshot = run.evidence_snapshot_json or {}
    versions = snapshot.get("versions")
    return RunDetailOut(
        id=run.id,
        site_id=run.site_id,
        status=run.status,
        created_at=run.created_at,
        started_at=run.started_at,
        completed_at=run.completed_at,
        ruleset_version=run.ruleset_version,
        config_version=run.config_version_id,
        last_error=run.last_error,
        evidence_readonly=EvidenceReadonlyOut(
            fingerprint=run.input_fingerprint,
            versions=versions,
        ),
        findings=[_finding_out(f) for f in findings],
    )


def _finding_action(
    *,
    site_id: uuid.UUID,
    finding_id: uuid.UUID,
    target: str,
    db: Session,
) -> FindingActionOut:
    if db.get(Site, site_id) is None:
        raise api_error("not_found", "Site not found", 404)
    finding = db.get(DiagnosisFinding, finding_id)
    if finding is None or finding.site_id != site_id:  # 跨站 → 404
        raise api_error("not_found", "Finding not found", 404)
    run = db.get(DiagnosisRun, finding.run_id)
    if run is None or run.status not in ("complete", "failed"):
        raise api_error("invalid_state_transition", "run is not terminal", 409)
    if target == "dismissed":
        if finding.status not in ("open", "acknowledged"):
            raise api_error(
                "invalid_state_transition", f"cannot dismiss finding in {finding.status}", 409
            )
    elif finding.status != "open":
        raise api_error(
            "invalid_state_transition", f"cannot acknowledge finding in {finding.status}", 409
        )
    finding.status = target
    db.flush()
    record_audit_event(
        db,
        action=f"diagnosis.finding_{target}",
        site_id_historical=site_id,
        payload={"finding_id": str(finding.id), "run_id": str(run.id), "to_status": target},
    )
    db.commit()
    return FindingActionOut(site_id=site_id, finding_id=finding.id, status=finding.status)


@router.post("/diagnosis/findings/{finding_id}/acknowledge", response_model=FindingActionOut)
def acknowledge_finding(
    site_id: uuid.UUID,
    finding_id: uuid.UUID,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> FindingActionOut:
    return _finding_action(site_id=site_id, finding_id=finding_id, target="acknowledged", db=db)


@router.post("/diagnosis/findings/{finding_id}/dismiss", response_model=FindingActionOut)
def dismiss_finding(
    site_id: uuid.UUID,
    finding_id: uuid.UUID,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> FindingActionOut:
    return _finding_action(site_id=site_id, finding_id=finding_id, target="dismissed", db=db)


@router.post(
    "/diagnosis/findings/{finding_id}/suggestion",
    response_model=SuggestionAccepted,
    status_code=202,
)
async def create_suggestion(
    site_id: uuid.UUID,
    finding_id: uuid.UUID,
    body: SuggestionRequest | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SuggestionAccepted:
    _get_site_or_404(db, site_id)
    task_type = body.task_type if body else "suggestion_brief"
    if task_type not in SUPPORTED_TASK_TYPES:
        raise api_error("validation_error", f"unsupported task_type: {task_type}", 422)

    async def _enqueue(task_id: str) -> None:
        from app.workers.enqueue import enqueue_suggestion_job

        await enqueue_suggestion_job(task_id=task_id)

    try:
        task = agent_orchestrator.request_suggestion(
            db,
            site_id=site_id,
            finding_id=finding_id,
            task_type=task_type,
            enqueue=None,  # enqueue after commit below
            actor_user_id=current_user.id,
        )
    except agent_orchestrator.SuggestionConflict as exc:
        raise api_error(
            "suggestion_conflict",
            str(exc),
            409,
        ) from None
    except agent_orchestrator.SuggestionNotFound:
        raise api_error("not_found", "Finding not found", 404) from None

    db.commit()
    try:
        await _enqueue(str(task.id))
    except Exception:  # noqa: BLE001 — enqueue failure mirrors A5: failed row
        task.generation_status = "failed"
        task.generation_error = "enqueue_failed"
        db.commit()
        record_audit_event(
            db,
            action="agent.suggestion_failed",
            actor_user_id=current_user.id,
            site_id_historical=site_id,
            payload={"task_id": str(task.id), "error": "enqueue_failed"},
        )
        db.commit()
        raise api_error("llm_unavailable", "Failed to enqueue generation job", 503) from None

    return SuggestionAccepted(
        site_id=site_id,
        finding_id=finding_id,
        task_id=task.id,
        generation_status=task.generation_status,
    )


# --- OPENAPI_PHASE2 §5: 规则配置版本（不可变内容 + 显式发布） ---

# config_json 顶层键（AI_DIAGNOSIS_RULES §1.2）
RULE_CONFIG_TOP_KEYS = {"rules", "brand_terms_extra", "windows"}
# 每规则条目允许的键
RULE_CONFIG_RULE_ENTRY_KEYS = {"enabled", "thresholds", "page_types", "brand_terms"}
_CONFIG_SCALAR_TYPES = (bool, int, float, str)


class RuleConfigCreateIn(BaseModel):
    config_json: dict[str, Any] = Field(default_factory=dict)


class RuleConfigItemOut(BaseModel):
    id: uuid.UUID
    site_id: uuid.UUID
    version: int
    status: str
    config_hash: str
    published_at: object | None
    created_at: object


class RuleConfigListOut(BaseModel):
    site_id: uuid.UUID
    items: list[RuleConfigItemOut]
    published_version: int | None


class RuleConfigDetailOut(RuleConfigItemOut):
    config_json: dict[str, Any]


class RuleConfigPublishedOut(BaseModel):
    site_id: uuid.UUID
    id: uuid.UUID
    version: int
    status: str
    published_at: object | None


def _known_rule_ids() -> set[str]:
    """当前 ruleset 注册的全部 rule_id（与 agent_orchestrator._rule_registry 同源）。"""
    from app.services.rules_backlinks import register_r4_rules
    from app.services.rules_content import register_r3_rules
    from app.services.rules_keywords import register_r2_rules
    from app.services.rules_tech import register_r1_rules

    registry: dict[str, Any] = {}
    register_r1_rules(registry)
    register_r2_rules(registry)
    register_r3_rules(registry)
    register_r4_rules(registry)
    return set(registry)


def _validate_rule_config_json(config_json: dict[str, Any]) -> None:
    """422 schema 校验（OPENAPI §5）：结构、键名与值类型；未知 rule_id 拒绝。"""
    if not isinstance(config_json, dict):
        raise api_error("validation_error", "config_json must be an object", 422)
    unknown_top = sorted(set(config_json) - RULE_CONFIG_TOP_KEYS)
    if unknown_top:
        raise api_error(
            "validation_error", f"unknown config keys: {', '.join(unknown_top)}", 422
        )

    rules = config_json.get("rules")
    if rules is not None:
        if not isinstance(rules, dict):
            raise api_error("validation_error", "config_json.rules must be an object", 422)
        known = _known_rule_ids()
        for rule_id, entry in rules.items():
            if rule_id not in known:
                raise api_error(
                    "validation_error", f"unknown rule_id in config: {rule_id}", 422
                )
            if not isinstance(entry, dict):
                raise api_error(
                    "validation_error", f"config for {rule_id} must be an object", 422
                )
            unknown_keys = sorted(set(entry) - RULE_CONFIG_RULE_ENTRY_KEYS)
            if unknown_keys:
                raise api_error(
                    "validation_error",
                    f"unknown keys for {rule_id}: {', '.join(unknown_keys)}",
                    422,
                )
            if "enabled" in entry and not isinstance(entry["enabled"], bool):
                raise api_error(
                    "validation_error", f"{rule_id}.enabled must be a boolean", 422
                )
            thresholds = entry.get("thresholds")
            if thresholds is not None:
                if not isinstance(thresholds, dict):
                    raise api_error(
                        "validation_error", f"{rule_id}.thresholds must be an object", 422
                    )
                for key, value in thresholds.items():
                    if not isinstance(key, str) or not isinstance(value, _CONFIG_SCALAR_TYPES):
                        raise api_error(
                            "validation_error",
                            f"{rule_id}.thresholds.{key} must be a scalar",
                            422,
                        )
            for key in ("page_types", "brand_terms"):
                value = entry.get(key)
                if value is None:
                    continue
                if not isinstance(value, list) or not all(
                    isinstance(item, str) for item in value
                ):
                    raise api_error(
                        "validation_error", f"{rule_id}.{key} must be a list of strings", 422
                    )

    brand_extra = config_json.get("brand_terms_extra")
    if brand_extra is not None and (
        not isinstance(brand_extra, list) or not all(isinstance(item, str) for item in brand_extra)
    ):
        raise api_error("validation_error", "brand_terms_extra must be a list of strings", 422)

    windows = config_json.get("windows")
    if windows is not None:
        if not isinstance(windows, dict):
            raise api_error("validation_error", "windows must be an object", 422)
        for key, value in windows.items():
            if not isinstance(key, str) or not isinstance(value, _CONFIG_SCALAR_TYPES):
                raise api_error("validation_error", f"windows.{key} must be a scalar", 422)


def _config_hash(config_json: dict[str, Any]) -> str:
    payload = json.dumps(config_json, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _lock_site_row(db: Session, site_id: uuid.UUID) -> None:
    """站点行锁——串行化版本分配与发布切换（DATA_DICTIONARY §2）。"""
    db.execute(text("SELECT id FROM sites WHERE id = :sid FOR UPDATE"), {"sid": site_id})


def _rule_config_item_out(row: DiagnosisRuleConfigVersion) -> RuleConfigItemOut:
    return RuleConfigItemOut(
        id=row.id,
        site_id=row.site_id,
        version=row.version,
        status=row.status,
        config_hash=row.config_hash,
        published_at=row.published_at,
        created_at=row.created_at,
    )


@router.get("/diagnosis/rule-configs", response_model=RuleConfigListOut)
def list_rule_configs(
    site_id: uuid.UUID,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RuleConfigListOut:
    if db.get(Site, site_id) is None:
        raise api_error("not_found", "Site not found", 404)
    rows = list(
        db.scalars(
            select(DiagnosisRuleConfigVersion)
            .where(DiagnosisRuleConfigVersion.site_id == site_id)
            .order_by(DiagnosisRuleConfigVersion.version.desc())
        ).all()
    )
    published_version = next((row.version for row in rows if row.status == "published"), None)
    return RuleConfigListOut(
        site_id=site_id,
        items=[_rule_config_item_out(row) for row in rows],
        published_version=published_version,
    )


@router.get("/diagnosis/rule-configs/{config_id}", response_model=RuleConfigDetailOut)
def get_rule_config(
    site_id: uuid.UUID,
    config_id: uuid.UUID,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RuleConfigDetailOut:
    if db.get(Site, site_id) is None:
        raise api_error("not_found", "Site not found", 404)
    row = db.get(DiagnosisRuleConfigVersion, config_id)
    if row is None or row.site_id != site_id:  # 跨站 → 404
        raise api_error("not_found", "Rule config not found", 404)
    detail = _rule_config_item_out(row)
    return RuleConfigDetailOut(
        **detail.model_dump(),
        config_json=dict(row.config_json or {}),
    )


@router.post("/diagnosis/rule-configs", response_model=RuleConfigItemOut, status_code=201)
def create_rule_config(
    site_id: uuid.UUID,
    body: RuleConfigCreateIn | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RuleConfigItemOut:
    _get_site_or_404(db, site_id)
    check_rate_limit(
        "rule_configs",
        str(site_id),
        limit=RULE_CONFIGS_PER_SITE_PER_HOUR,
        window_seconds=3600,
    )
    config_json = dict(body.config_json) if body else {}
    _validate_rule_config_json(config_json)

    _lock_site_row(db, site_id)  # 串行化 version 分配，防并发撞 (site_id, version)
    current_max = db.scalar(
        select(func.max(DiagnosisRuleConfigVersion.version)).where(
            DiagnosisRuleConfigVersion.site_id == site_id
        )
    )
    row = DiagnosisRuleConfigVersion(
        id=uuid.uuid4(),
        site_id=site_id,
        version=int(current_max or 0) + 1,
        config_json=config_json,
        config_hash=_config_hash(config_json),
        status="draft",
        created_by=current_user.id,
    )
    db.add(row)
    db.flush()
    record_audit_event(
        db,
        action="diagnosis.rule_config_created",
        actor_user_id=current_user.id,
        site_id_historical=site_id,
        payload={"config_id": str(row.id), "version": row.version},
    )
    db.commit()
    return _rule_config_item_out(row)


@router.post("/diagnosis/rule-configs/{config_id}/publish", response_model=RuleConfigPublishedOut)
def publish_rule_config(
    site_id: uuid.UUID,
    config_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RuleConfigPublishedOut:
    _get_site_or_404(db, site_id)
    check_rate_limit(
        "rule_configs",
        str(site_id),
        limit=RULE_CONFIGS_PER_SITE_PER_HOUR,
        window_seconds=3600,
    )

    _lock_site_row(db, site_id)  # 同事务串行化：旧 published → superseded → 新 draft → published
    row = db.get(DiagnosisRuleConfigVersion, config_id)
    if row is None or row.site_id != site_id:  # 跨站 → 404
        raise api_error("not_found", "Rule config not found", 404)
    if row.status != "draft":
        raise api_error(
            "invalid_state_transition",
            f"cannot publish rule config in status {row.status}",
            422,
        )

    old_published = db.scalars(
        select(DiagnosisRuleConfigVersion).where(
            DiagnosisRuleConfigVersion.site_id == site_id,
            DiagnosisRuleConfigVersion.status == "published",
        )
    ).all()
    for old in old_published:
        old.status = "superseded"
    db.flush()  # 先落 superseded，避免 UPDATE 顺序违反 one_published 部分唯一索引
    row.status = "published"
    row.published_at = datetime.now(tz=timezone.utc)

    try:
        db.flush()
    except IntegrityError:
        # 并发发布冲突兜底（行锁已串行化，正常不可达）
        db.rollback()
        raise api_error("config_publish_conflict", "Rule config publish conflict", 409) from None

    record_audit_event(
        db,
        action="diagnosis.rule_config_published",
        actor_user_id=current_user.id,
        site_id_historical=site_id,
        payload={"config_id": str(row.id), "version": row.version},
    )
    db.commit()
    return RuleConfigPublishedOut(
        site_id=site_id,
        id=row.id,
        version=row.version,
        status=row.status,
        published_at=row.published_at,
    )
