"""Agent suggestion orchestration — Task 11 slice (AGENT_TASK_CONTRACT §3/§7.1).

Scope: single-finding manual entry (`POST /diagnosis/findings/{id}/suggestion`).
Manager batch drafts arrive with T13+. Generation failure NEVER produces a
human-task terminal state (§3): the row stays generation_status=failed with
status NULL, retryable.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timezone
from typing import Any, Callable

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.llm.prompts import build_suggestion_system_prompt, wrap_untrusted_content
from app.models import AgentTask, DiagnosisFinding, DiagnosisRun
from app.models.geo import GeoFinding
from app.services.agent_source import (
    AGENT_TASK_TYPES,
    GEO_TASK_TYPES,
    SOURCE_GEO,
    SOURCE_SEO,
    default_task_type_for_rule,
    resolve_seo_finding_id,
)
from app.services.audit import record_audit_event
from app.config import get_settings

MAX_TASK_TYPE = frozenset(AGENT_TASK_TYPES)
ACTIVE_STATUSES = ("proposed", "approved", "blocked")
EVIDENCE_BLOCK_MAX_CHARS = 4000


class GeoTasksDisabled(Exception):
    """GEO agent writes blocked until D18-F (geo_tasks_enabled)."""


class SuggestionConflict(Exception):
    """Active or in-flight task already exists for (finding, task_type)."""


class SuggestionNotFound(Exception):
    """Finding does not exist for this site."""


class GenerationFailed(Exception):
    """LLM generation or template validation failed (row already marked)."""


def _evidence_dict(finding: DiagnosisFinding, run: DiagnosisRun | None) -> dict[str, Any]:
    """Server-side auto-filled evidence from the FROZEN snapshot (反编造)."""
    return {
        "finding_evidence": finding.evidence,
        "rule_id": finding.rule_id,
        "causal_layer": finding.causal_layer,
        "severity": finding.severity,
        "ruleset_version": finding.ruleset_version,
        "run_fingerprint": run.input_fingerprint if run else None,
        "versions": (run.evidence_snapshot_json or {}).get("versions")
        if run
        else None,
    }


def _evidence_block(finding: DiagnosisFinding, run: DiagnosisRun | None) -> str:
    text = json.dumps(_evidence_dict(finding, run), ensure_ascii=False, default=str)
    if len(text) > EVIDENCE_BLOCK_MAX_CHARS:
        text = text[:EVIDENCE_BLOCK_MAX_CHARS]
    return wrap_untrusted_content(text)


def request_suggestion(
    db: Session,
    *,
    site_id: uuid.UUID,
    finding_id: uuid.UUID,
    task_type: str = "suggestion_brief",
    enqueue: Callable[[str], Any] | None = None,
    actor_user_id: uuid.UUID | None = None,
) -> AgentTask:
    """Create (or retry a failed) SEO generation row; enqueue the worker job."""
    if task_type not in MAX_TASK_TYPE or task_type in GEO_TASK_TYPES:
        if task_type in GEO_TASK_TYPES:
            raise ValueError("use request_geo_suggestion for GEO task types")
        raise ValueError(f"unsupported task_type: {task_type}")

    finding = db.scalar(
        select(DiagnosisFinding).where(
            DiagnosisFinding.site_id == site_id, DiagnosisFinding.id == finding_id
        )
    )
    if finding is None:
        raise SuggestionNotFound()

    # Prefer R4-mapped task_type when caller left default
    if task_type == "suggestion_brief":
        mapped = default_task_type_for_rule(finding.rule_id, "suggestion_brief")
        if mapped in MAX_TASK_TYPE and mapped not in GEO_TASK_TYPES:
            task_type = mapped

    existing = db.scalar(
        select(AgentTask).where(
            AgentTask.site_id == site_id,
            AgentTask.source_kind == SOURCE_SEO,
            AgentTask.seo_finding_id == finding_id,
            AgentTask.task_type == task_type,
        )
    )
    if existing is None:
        # Legacy rows before backfill may only have finding_id
        existing = db.scalar(
            select(AgentTask).where(
                AgentTask.site_id == site_id,
                AgentTask.finding_id == finding_id,
                AgentTask.task_type == task_type,
            )
        )
    if existing is not None:
        if existing.status in ACTIVE_STATUSES:
            raise SuggestionConflict("active_task_exists")
        if existing.generation_status in ("pending", "running"):
            raise SuggestionConflict("generation_in_progress")
        existing.generation_error = None
        existing.brief_json = {}
        existing.source_kind = SOURCE_SEO
        existing.seo_finding_id = finding_id
        existing.finding_id = finding_id
        existing.geo_finding_id = None
        task = existing
    else:
        task = AgentTask(
            site_id=site_id,
            finding_id=finding_id,
            source_kind=SOURCE_SEO,
            seo_finding_id=finding_id,
            geo_finding_id=None,
            task_type=task_type,
            title=finding.title,
            brief_json={},
            generation_status="pending",
        )
        db.add(task)
    db.flush()

    record_audit_event(
        db,
        action="agent.suggestion_requested",
        actor_user_id=actor_user_id,
        site_id_historical=site_id,
        payload={
            "task_id": str(task.id),
            "finding_id": str(finding_id),
            "seo_finding_id": str(finding_id),
            "source_kind": SOURCE_SEO,
            "task_type": task_type,
        },
    )

    if enqueue is not None:
        enqueue(str(task.id))
    return task


def request_geo_suggestion(
    db: Session,
    *,
    site_id: uuid.UUID,
    geo_finding_id: uuid.UUID,
    task_type: str | None = None,
    enqueue: Callable[[str], Any] | None = None,
    actor_user_id: uuid.UUID | None = None,
) -> AgentTask:
    """D18-F: create GEO agent task from geo_findings."""
    if not get_settings().geo_tasks_enabled:
        raise GeoTasksDisabled()

    finding = db.scalar(
        select(GeoFinding).where(
            GeoFinding.site_id == site_id, GeoFinding.id == geo_finding_id
        )
    )
    if finding is None:
        raise SuggestionNotFound()

    resolved_type = task_type or default_task_type_for_rule(
        finding.rule_id, "geo_mention_brief"
    )
    if resolved_type not in GEO_TASK_TYPES:
        raise ValueError(f"unsupported GEO task_type: {resolved_type}")

    existing = db.scalar(
        select(AgentTask).where(
            AgentTask.site_id == site_id,
            AgentTask.source_kind == SOURCE_GEO,
            AgentTask.geo_finding_id == geo_finding_id,
            AgentTask.task_type == resolved_type,
        )
    )
    if existing is not None:
        if existing.status in ACTIVE_STATUSES:
            raise SuggestionConflict("active_task_exists")
        if existing.generation_status in ("pending", "running"):
            raise SuggestionConflict("generation_in_progress")
        existing.generation_error = None
        existing.brief_json = {}
        task = existing
    else:
        task = AgentTask(
            site_id=site_id,
            finding_id=None,
            source_kind=SOURCE_GEO,
            seo_finding_id=None,
            geo_finding_id=geo_finding_id,
            task_type=resolved_type,
            title=finding.title,
            brief_json={},
            generation_status="pending",
        )
        db.add(task)
    db.flush()

    record_audit_event(
        db,
        action="agent.suggestion_requested",
        actor_user_id=actor_user_id,
        site_id_historical=site_id,
        payload={
            "task_id": str(task.id),
            "geo_finding_id": str(geo_finding_id),
            "source_kind": SOURCE_GEO,
            "task_type": resolved_type,
        },
    )
    if enqueue is not None:
        enqueue(str(task.id))
    return task


def claim_suggestion_task(db: Session, *, task_id: uuid.UUID) -> AgentTask | None:
    """pending/failed → running conditional claim (fencing; None if not claimable).

    failed→running is the contract §3 retry path; attempts increment per claim.
    """
    row = db.execute(
        update(AgentTask)
        .where(
            AgentTask.id == task_id,
            AgentTask.generation_status.in_(["pending", "failed"]),
        )
        .values(
            generation_status="running",
            generation_attempts=AgentTask.generation_attempts + 1,
        )
        .returning(AgentTask.id)
    ).first()
    db.commit()
    if row is None:
        return None
    return db.get(AgentTask, task_id)


def _validate_model_brief(payload: Any) -> tuple[str, list[str], str]:
    """Template check: only title/action_steps/risk_notes accepted from the model.

    evidence 与 user_experience_field 由服务端填充/留空——模型无法编造数据字段。
    """
    if not isinstance(payload, dict):
        raise GenerationFailed("template_invalid: output not a JSON object")
    title = payload.get("title")
    if title is not None and (not isinstance(title, str) or not title.strip()):
        raise GenerationFailed("template_invalid: title must be a non-empty string")
    action_steps = payload.get("action_steps")
    if (
        not isinstance(action_steps, list)
        or not action_steps
        or not all(isinstance(step, str) and step.strip() for step in action_steps)
    ):
        raise GenerationFailed("template_invalid: action_steps must be a non-empty string list")
    risk_notes = payload.get("risk_notes")
    if not isinstance(risk_notes, str):
        raise GenerationFailed("template_invalid: risk_notes must be a string")
    return (
        (title or "").strip(),
        [step.strip() for step in action_steps],
        risk_notes,
    )


def run_suggestion_generation(
    db: Session,
    *,
    task_id: uuid.UUID,
    owner: str = "worker",
    provider: Any | None = None,
    logical_request_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    """Worker body: claim → LLM (purpose=suggestion) → validate → proposed/failed.

    Returns {"status": "proposed" | "failed", ...}. Never raises for LLM errors.
    """
    task = db.get(AgentTask, task_id)
    if task is None:
        return {"status": "missing_task"}

    claimed = claim_suggestion_task(db, task_id=task_id)
    if claimed is None:
        return {"status": "not_claimable"}
    task = claimed

    if (task.source_kind or SOURCE_SEO) == SOURCE_GEO:
        return _run_geo_suggestion_generation(
            db, task=task, provider=provider, logical_request_id=logical_request_id, owner=owner
        )

    seo_id = resolve_seo_finding_id(task)
    finding = db.get(DiagnosisFinding, seo_id) if seo_id else None
    if finding is None:
        return _fail(db, task, "finding_missing")

    run = db.scalar(
        select(DiagnosisRun).where(DiagnosisRun.id == finding.run_id)
    )

    if provider is None:
        from app.api.deps import get_llm_provider  # production wiring

        provider = get_llm_provider()

    messages = [
        {
            "role": "system",
            "content": build_suggestion_system_prompt(
                task_type=task.task_type,
                finding={
                    "rule_id": finding.rule_id,
                    "causal_layer": finding.causal_layer,
                    "severity": finding.severity,
                    "title": finding.title,
                    "detail": finding.detail,
                },
                evidence_block=_evidence_block(finding, run),
            ),
        },
        {
            "role": "user",
            "content": (
                f"Finding：{finding.title}\n{finding.detail}\n\n"
                "请输出 JSON：{\"title\": str, \"action_steps\": [str, ...], "
                "\"risk_notes\": str}。"
            ),
        },
    ]

    lid = logical_request_id or uuid.uuid4()
    try:
        result = provider.complete(task.site_id, "suggestion", lid, messages)
    except Exception as exc:  # LLM quota/unavailable/egress → failed row, no terminal
        return _fail(db, task, type(exc).__name__)

    if result.status != "ok" or result.content is None:
        return _fail(db, task, result.error_code or "llm_failed")

    try:
        payload = json.loads(result.content)
        title, action_steps, risk_notes = _validate_model_brief(payload)
    except GenerationFailed as exc:
        return _fail(db, task, str(exc))
    except (json.JSONDecodeError, ValueError):
        return _fail(db, task, "template_invalid")

    task.title = title or finding.title
    task.brief_json = {
        "evidence": _evidence_dict(finding, run),
        "action_steps": action_steps,
        "risk_notes": risk_notes,
        "user_experience_field": "",  # 留空给用户（冻结 §2）
    }
    task.generation_status = "succeeded"
    task.status = "proposed"  # 人工任务仅在 succeeded 后存在（§5 CHECK）
    task.generation_error = None
    db.flush()
    record_audit_event(
        db,
        action="agent.suggestion_generated",
        site_id_historical=task.site_id,
        payload={
            "task_id": str(task.id),
            "finding_id": str(seo_id),
            "seo_finding_id": str(seo_id),
            "source_kind": SOURCE_SEO,
            "logical_request_id": str(lid),
            "owner": owner,
        },
    )
    db.commit()
    return {"status": "proposed", "task_id": str(task.id)}


def _run_geo_suggestion_generation(
    db: Session,
    *,
    task: AgentTask,
    provider: Any | None,
    logical_request_id: uuid.UUID | None,
    owner: str | None,
) -> dict[str, Any]:
    if not get_settings().geo_tasks_enabled:
        return _fail(db, task, "geo_tasks_disabled")
    finding = db.get(GeoFinding, task.geo_finding_id) if task.geo_finding_id else None
    if finding is None:
        return _fail(db, task, "finding_missing")

    if provider is None:
        from app.api.deps import get_llm_provider

        provider = get_llm_provider()

    evidence = {
        "finding_evidence": finding.evidence,
        "rule_id": finding.rule_id,
        "severity": finding.severity,
        "metric_grade_at_open": finding.metric_grade_at_open,
        "ruleset_version": finding.ruleset_version,
        "geo_run_id": str(finding.run_id),
    }
    block = json.dumps(evidence, ensure_ascii=False, default=str)
    if len(block) > EVIDENCE_BLOCK_MAX_CHARS:
        block = block[:EVIDENCE_BLOCK_MAX_CHARS]
    messages = [
        {
            "role": "system",
            "content": build_suggestion_system_prompt(
                task_type=task.task_type,
                finding={
                    "rule_id": finding.rule_id,
                    "causal_layer": "geo_observation",
                    "severity": finding.severity,
                    "title": finding.title,
                    "detail": finding.detail,
                },
                evidence_block=wrap_untrusted_content(block),
            ),
        },
        {
            "role": "user",
            "content": (
                f"Finding：{finding.title}\n{finding.detail}\n\n"
                "请输出 JSON：{\"title\": str, \"action_steps\": [str, ...], "
                "\"risk_notes\": str}。"
            ),
        },
    ]
    lid = logical_request_id or uuid.uuid4()
    try:
        result = provider.complete(task.site_id, "suggestion", lid, messages)
    except Exception as exc:
        return _fail(db, task, type(exc).__name__)
    if result.status != "ok" or result.content is None:
        return _fail(db, task, result.error_code or "llm_failed")
    try:
        payload = json.loads(result.content)
        title, action_steps, risk_notes = _validate_model_brief(payload)
    except GenerationFailed as exc:
        return _fail(db, task, str(exc))
    except (json.JSONDecodeError, ValueError):
        return _fail(db, task, "template_invalid")

    task.title = title or finding.title
    task.brief_json = {
        "evidence": evidence,
        "action_steps": action_steps,
        "risk_notes": risk_notes,
        "user_experience_field": "",
    }
    task.generation_status = "succeeded"
    task.status = "proposed"
    task.generation_error = None
    db.flush()
    record_audit_event(
        db,
        action="agent.suggestion_generated",
        site_id_historical=task.site_id,
        payload={
            "task_id": str(task.id),
            "geo_finding_id": str(task.geo_finding_id),
            "source_kind": SOURCE_GEO,
            "logical_request_id": str(lid),
            "owner": owner,
        },
    )
    db.commit()
    return {"status": "proposed", "task_id": str(task.id)}


def _fail(db: Session, task: AgentTask, error: str) -> dict[str, Any]:
    task.generation_status = "failed"
    task.generation_error = error[:500]
    task.status = None  # 绝不产生人工任务终态（§3）
    db.flush()
    record_audit_event(
        db,
        action="agent.suggestion_failed",
        site_id_historical=task.site_id,
        payload={
            "task_id": str(task.id),
            "error": error[:500],
        },
    )
    db.commit()
    return {"status": "failed", "task_id": str(task.id), "error": error}


# --- 人工任务状态机（AGENT_TASK_CONTRACT §4.1 冻结迁移表；T12） ---

LEGAL_TRANSITIONS: dict[str, dict[str, str]] = {
    "approve": {"proposed": "approved", "blocked": "approved"},
    "dismiss": {
        "proposed": "dismissed",
        "approved": "dismissed",
        "blocked": "dismissed",
    },
    "complete": {"approved": "completed", "blocked": "completed"},
    "block": {"approved": "blocked"},
    "reopen": {"dismissed": "proposed"},
}


class TaskTransitionError(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


_TRANSITION_FIELDS = {
    "approve": ("approved_by", "approved_at"),
    "reopen": ("reopened_by", "reopened_at"),
}

# 审计 action 必须是完整英文词；禁止 `action + "d"`（dismiss→dismissd / block→blockd）。
_AUDIT_ACTION_BY_TRANSITION = {
    "approve": "agent.task_approved",
    "dismiss": "agent.task_dismissed",
    "block": "agent.task_blocked",
    "complete": "agent.task_completed",
    "reopen": "agent.task_reopened",
}


def transition_task(
    db: Session,
    *,
    task_id: uuid.UUID,
    action: str,
    actor_user_id: uuid.UUID,
    reason: str | None = None,
    now: Any | None = None,
) -> AgentTask:
    """Apply one frozen state-machine transition with conditional-update fencing.

    Illegal migration / generation-incomplete row → TaskTransitionError (422 at API).
    """
    if action not in LEGAL_TRANSITIONS:
        raise TaskTransitionError("unknown_action")

    task = db.get(AgentTask, task_id)
    if task is None:
        raise TaskTransitionError("task_not_found")
    current = task.status
    if current is None:
        # pending/running/failed 生成行不参与人工状态机（§3/§5）
        raise TaskTransitionError("generation_not_succeeded")
    target = LEGAL_TRANSITIONS[action].get(current)
    if target is None:
        raise TaskTransitionError("invalid_state_transition")

    if action == "dismiss":
        if not reason:
            raise TaskTransitionError("dismissed_reason_required")
        task.dismissed_reason = reason
    if action == "block":
        if not reason:
            raise TaskTransitionError("blocked_reason_required")
        task.blocked_reason = reason
    if action == "reopen":
        task.reopened_by = actor_user_id
        task.reopened_at = now or datetime.now(timezone.utc)
    if action == "approve":
        task.approved_by = actor_user_id
        task.approved_at = now or datetime.now(timezone.utc)
    if action == "complete":
        task.completed_at = now or datetime.now(timezone.utc)
    task.status = target
    db.flush()

    record_audit_event(
        db,
        action=_AUDIT_ACTION_BY_TRANSITION[action],
        actor_user_id=actor_user_id,
        site_id_historical=task.site_id,
        payload={
            "task_id": str(task.id),
            "from_status": current,
            "to_status": target,
            "reason": reason,
        },
    )
    return task


# --- Manager 编排（AGENT_TASK_CONTRACT §7：与诊断解耦；T14） ---
#
# 触发：诊断 run 终态 complete 后独立异步触发；编排失败独立重试
# （幂等：同 run_id 同批次仅产出一次清单，按批次审计指纹去重）；
# 失败不影响诊断 run 终态。编排禁止否决/修改 findings，禁止跳过审批。


MANAGER_TASK_TYPE = "suggestion_brief"
_SEVERITY_RANK = {"high": 3, "medium": 2, "low": 1}
ORCHESTRATION_ACTIONS = (
    "agent.orchestration_triggered",
    "agent.orchestration_batch",
    "agent.orchestration_failed",
)


def _rule_registry() -> dict[str, Any]:
    """rule_id → DiagnosisRule（读 suggestion_template / limitations，零 LLM）。"""
    from app.services.rules_backlinks import register_r4_rules
    from app.services.rules_content import register_r3_rules
    from app.services.rules_keywords import register_r2_rules
    from app.services.rules_tech import register_r1_rules

    registry: dict[str, Any] = {}
    register_r1_rules(registry)
    register_r2_rules(registry)
    register_r3_rules(registry)
    register_r4_rules(registry)
    return registry


def _draft_brief(finding: DiagnosisFinding, run: DiagnosisRun | None, rule: Any) -> dict[str, Any]:
    """Server-side template draft — evidence 自动填充，用户体验字段留空（§2）。"""
    spec = getattr(rule, "spec", None)
    if spec is not None:
        action_steps = [spec.suggestion_template]
        risk_notes = spec.limitations
    else:
        # 非规则引擎来源（如 GATE-*）退化为 finding 自身内容，不编造数据。
        action_steps = [finding.detail]
        risk_notes = ""
    return {
        "evidence": _evidence_dict(finding, run),
        "action_steps": action_steps,
        "risk_notes": risk_notes,
        "user_experience_field": "",  # 留空给用户（冻结 §2）
    }


def _orchestration_batched(db: Session, *, run_id: uuid.UUID) -> bool:
    """幂等键：同 run_id 的批次已产出过清单 → 跳过（审计为权威账）。"""
    from app.models import AuditEvent

    row = db.scalars(
        select(AuditEvent).where(
            AuditEvent.action == "agent.orchestration_batch",
            AuditEvent.payload["run_id"].as_string() == str(run_id),
        )
    ).first()
    return row is not None


def dedup_by_identity(findings: list[DiagnosisFinding]) -> list[DiagnosisFinding]:
    """§7：按 finding_identity 跨规则去重合并（同页面同问题合并展示）。

    输入必须已按因果链优先级排序；每 identity 保留优先级最高的一条。
    DB 约束 uq_diagnosis_findings_run_identity 已保证 run 内唯一，此合并
    为契约要求的防御层（不同 run/来源合并时仍生效）。
    """
    deduped: dict[str, DiagnosisFinding] = {}
    for f in findings:
        deduped.setdefault(f.finding_identity_hash, f)
    return list(deduped.values())


def run_manager_orchestration(
    db: Session,
    *,
    run_id: uuid.UUID,
    owner: str = "manager",
) -> dict[str, Any]:
    """Manager batch draft: open findings → layer-ordered, deduped, proposed tasks.

    Returns a status dict; never raises for orchestration errors (independent
    retry path — the diagnosis run terminal state is untouched).
    """
    run = db.get(DiagnosisRun, run_id)
    if run is None:
        return {"status": "missing_run", "run_id": str(run_id)}
    if run.status != "complete":
        return {"status": "skipped", "reason": "run_not_complete", "run_id": str(run_id)}

    try:
        if _orchestration_batched(db, run_id=run_id):
            return {"status": "already_batched", "run_id": str(run_id)}

        record_audit_event(
            db,
            action="agent.orchestration_triggered",
            site_id_historical=run.site_id,
            payload={"run_id": str(run_id), "owner": owner},
        )

        findings = list(
            db.scalars(
                select(DiagnosisFinding).where(
                    DiagnosisFinding.run_id == run_id,
                    DiagnosisFinding.status == "open",  # blocked/insufficient_data 不产建议
                )
            ).all()
        )
        # §7：因果链层 asc → severity 降序 → 稳定序（created_at/id）
        findings.sort(
            key=lambda f: (
                int(f.causal_layer),
                -_SEVERITY_RANK.get(f.severity, 0),
                f.created_at,
                str(f.id),
            )
        )

        # §7：按 finding_identity 跨规则去重合并（同页面同问题合并展示）
        ordered = dedup_by_identity(findings)

        registry = _rule_registry()
        created: list[AgentTask] = []
        skipped_existing = 0
        for f in ordered:
            # §7.1：已由人工入口生成（生成中/已成功）的 finding 跳过，不覆盖不重复；
            # 已 approved/completed/dismissed/blocked 的任务绝不重置。
            exists = db.scalar(
                select(AgentTask.id).where(
                    AgentTask.site_id == run.site_id,
                    AgentTask.source_kind == SOURCE_SEO,
                    AgentTask.seo_finding_id == f.id,
                    AgentTask.task_type == MANAGER_TASK_TYPE,
                    AgentTask.generation_status.in_(("pending", "running", "succeeded")),
                )
            )
            if exists is None:
                exists = db.scalar(
                    select(AgentTask.id).where(
                        AgentTask.finding_id == f.id,
                        AgentTask.task_type == MANAGER_TASK_TYPE,
                        AgentTask.generation_status.in_(
                            ("pending", "running", "succeeded")
                        ),
                    )
                )
            if exists is not None:
                skipped_existing += 1
                continue
            task = AgentTask(
                site_id=run.site_id,
                finding_id=f.id,
                source_kind=SOURCE_SEO,
                seo_finding_id=f.id,
                geo_finding_id=None,
                task_type=MANAGER_TASK_TYPE,
                title=f.title,
                brief_json=_draft_brief(f, run, registry.get(f.rule_id)),
                generation_status="succeeded",  # 服务端模板草稿，非 LLM 输出
                status="proposed",  # 全部 proposed，待人工批准（§7 禁止直接 approved）
            )
            db.add(task)
            created.append(task)
        db.flush()

        batch_fingerprint = hashlib.sha256(
            f"{run.site_id}:{run_id}".encode()
        ).hexdigest()
        record_audit_event(
            db,
            action="agent.orchestration_batch",
            site_id_historical=run.site_id,
            payload={
                "run_id": str(run_id),
                "batch_fingerprint": batch_fingerprint,
                "task_count": len(created),
                "skipped_existing": skipped_existing,
                "ordered_layers": [int(f.causal_layer) for f in ordered],
            },
        )
        db.commit()
        return {
            "status": "complete",
            "run_id": str(run_id),
            "task_count": len(created),
            "skipped_existing": skipped_existing,
        }
    except Exception as exc:  # noqa: BLE001 — 编排失败独立重试，不影响 run 终态
        db.rollback()
        record_audit_event(
            db,
            action="agent.orchestration_failed",
            site_id_historical=run.site_id,
            payload={"run_id": str(run_id), "error": f"{type(exc).__name__}: {exc}"[:500]},
        )
        db.commit()
        return {"status": "failed", "run_id": str(run_id), "error": type(exc).__name__}


__all__ = [
    "GenerationFailed",
    "GeoTasksDisabled",
    "SuggestionConflict",
    "SuggestionNotFound",
    "TaskTransitionError",
    "claim_suggestion_task",
    "dedup_by_identity",
    "request_geo_suggestion",
    "request_suggestion",
    "run_manager_orchestration",
    "run_suggestion_generation",
    "transition_task",
]
