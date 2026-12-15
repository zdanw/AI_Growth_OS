"""Agent task endpoints — Task 12 approvals (AGENT_TASK_CONTRACT §4, OPENAPI §2)
+ Task 13 list/detail (OPENAPI §2: `GET /agent/tasks`, `GET /agent/tasks/{id}`).

No code path here (or anywhere in phase-2) applies agent_tasks content to site
business tables — approval is orchestration only; execution is manual (人类).
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import select, tuple_
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.api.errors import api_error
from app.api.rate_limit import APPROVAL_PER_USER_PER_MINUTE, check_rate_limit
from app.db import get_db
from app.models import AgentTask, DiagnosisFinding, Site, User
from app.services import agent_orchestrator
from app.services.agent_orchestrator import TaskTransitionError

router = APIRouter(prefix="/sites/{site_id}", tags=["agent"])

TASK_TYPES = frozenset({"suggestion_brief", "content_update_plan", "observation_checklist"})
TASK_STATUSES = frozenset({"proposed", "approved", "completed", "dismissed", "blocked"})


class TaskActionRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=2000)


class BatchApproveRequest(BaseModel):
    ids: list[uuid.UUID] = Field(min_length=1, max_length=200)


class TaskActionOut(BaseModel):
    site_id: uuid.UUID
    task_id: uuid.UUID
    status: str


class BatchItemResult(BaseModel):
    task_id: uuid.UUID
    ok: bool
    status: str | None = None
    error: str | None = None


class BatchApproveOut(BaseModel):
    site_id: uuid.UUID
    items: list[BatchItemResult]


class TaskFindingSummary(BaseModel):
    id: uuid.UUID
    rule_id: str
    causal_layer: int
    severity: str


class TaskFindingDetail(TaskFindingSummary):
    title: str
    detail: str
    evidence: dict
    status: str


class TaskAuditOut(BaseModel):
    approved_by: uuid.UUID | None = None
    approved_at: object | None = None
    dismissed_reason: str | None = None
    completed_at: object | None = None
    reopened_at: object | None = None


class AgentTaskOut(BaseModel):
    """OPENAPI_PHASE2 §2 `AgentTaskOut`（+§7：响应体含 site_id；generation_error 供 UI 提示）。"""

    id: uuid.UUID
    site_id: uuid.UUID
    task_type: str
    status: str | None
    generation_status: str
    generation_error: str | None = None
    title: str
    brief: dict
    finding: TaskFindingSummary
    audit: TaskAuditOut
    created_at: object


class AgentTaskDetailOut(AgentTaskOut):
    finding: TaskFindingDetail  # 详情含来源 finding 与冻结证据展开


class AgentTaskListOut(BaseModel):
    site_id: uuid.UUID
    items: list[AgentTaskOut]
    next_cursor: str | None


def _audit_out(task: AgentTask) -> TaskAuditOut:
    return TaskAuditOut(
        approved_by=task.approved_by,
        approved_at=task.approved_at,
        dismissed_reason=task.dismissed_reason,
        completed_at=task.completed_at,
        reopened_at=task.reopened_at,
    )


def _finding_summary(f: DiagnosisFinding) -> TaskFindingSummary:
    return TaskFindingSummary(
        id=f.id, rule_id=f.rule_id, causal_layer=f.causal_layer, severity=f.severity
    )


def _finding_detail(f: DiagnosisFinding) -> TaskFindingDetail:
    return TaskFindingDetail(
        id=f.id,
        rule_id=f.rule_id,
        causal_layer=f.causal_layer,
        severity=f.severity,
        title=f.title,
        detail=f.detail,
        evidence=f.evidence or {},
        status=f.status,
    )


def _get_task_or_404(db: Session, site_id: uuid.UUID, task_id: uuid.UUID) -> AgentTask:
    """跨站归属校验：task 存在但不属于本站 → 与不存在同样 404（沿一期语义）。"""
    task = db.get(AgentTask, task_id)
    if task is None or task.site_id != site_id:
        raise api_error("not_found", "Task not found", 404)
    return task


@router.get("/agent/tasks", response_model=AgentTaskListOut)
def list_agent_tasks(
    site_id: uuid.UUID,
    status: str | None = Query(default=None),
    task_type: str | None = Query(default=None),
    causal_layer: int | None = Query(default=None, ge=1, le=6),
    cursor: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AgentTaskListOut:
    if db.get(Site, site_id) is None:
        raise api_error("not_found", "Site not found", 404)
    if status is not None and status not in TASK_STATUSES:
        raise api_error("validation_error", f"unsupported status filter: {status}", 422)
    if task_type is not None and task_type not in TASK_TYPES:
        raise api_error("validation_error", f"unsupported task_type filter: {task_type}", 422)

    stmt = (
        select(AgentTask)
        .join(DiagnosisFinding, DiagnosisFinding.id == AgentTask.finding_id)
        .where(AgentTask.site_id == site_id)
        .order_by(AgentTask.created_at.desc(), AgentTask.id.desc())
        .limit(limit + 1)
    )
    if status is not None:
        stmt = stmt.where(AgentTask.status == status)
    if task_type is not None:
        stmt = stmt.where(AgentTask.task_type == task_type)
    if causal_layer is not None:
        stmt = stmt.where(DiagnosisFinding.causal_layer == causal_layer)
    if cursor is not None:
        try:
            cursor_uuid = uuid.UUID(cursor)
        except ValueError as exc:
            raise api_error("validation_error", "Invalid cursor", 422) from exc
        cursor_task = db.get(AgentTask, cursor_uuid)
        if cursor_task is None or cursor_task.site_id != site_id:
            raise api_error("validation_error", "Invalid cursor", 422)
        stmt = stmt.where(
            tuple_(AgentTask.created_at, AgentTask.id)
            < tuple_(cursor_task.created_at, cursor_task.id)
        )

    rows = list(db.scalars(stmt).unique().all())
    next_cursor: str | None = None
    if len(rows) > limit:
        rows = rows[:limit]
        next_cursor = str(rows[-1].id)

    findings = {
        f.id: f
        for f in db.scalars(
            select(DiagnosisFinding).where(
                DiagnosisFinding.id.in_([t.finding_id for t in rows])
            )
        ).all()
    } if rows else {}

    return AgentTaskListOut(
        site_id=site_id,
        items=[
            AgentTaskOut(
                id=t.id,
                site_id=t.site_id,
                task_type=t.task_type,
                status=t.status,
                generation_status=t.generation_status,
                generation_error=t.generation_error,
                title=t.title,
                brief=t.brief_json or {},
                finding=_finding_summary(findings[t.finding_id]),
                audit=_audit_out(t),
                created_at=t.created_at,
            )
            for t in rows
        ],
        next_cursor=next_cursor,
    )


@router.get("/agent/tasks/{task_id}", response_model=AgentTaskDetailOut)
def get_agent_task(
    site_id: uuid.UUID,
    task_id: uuid.UUID,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AgentTaskDetailOut:
    if db.get(Site, site_id) is None:
        raise api_error("not_found", "Site not found", 404)
    task = _get_task_or_404(db, site_id, task_id)
    finding = db.get(DiagnosisFinding, task.finding_id)
    return AgentTaskDetailOut(
        id=task.id,
        site_id=task.site_id,
        task_type=task.task_type,
        status=task.status,
        generation_status=task.generation_status,
        generation_error=task.generation_error,
        title=task.title,
        brief=task.brief_json or {},
        finding=_finding_detail(finding),
        audit=_audit_out(task),
        created_at=task.created_at,
    )


def _transition(
    *,
    site_id: uuid.UUID,
    task_id: uuid.UUID,
    action: str,
    reason: str | None,
    needs_reason: bool,
    current_user: User,
    db: Session,
) -> TaskActionOut:
    if db.get(Site, site_id) is None:
        raise api_error("not_found", "Site not found", 404)
    check_rate_limit(
        "approvals", str(current_user.id), limit=APPROVAL_PER_USER_PER_MINUTE, window_seconds=60
    )
    if needs_reason and not reason:
        raise api_error("validation_error", f"{action} requires a reason", 422)
    try:
        task = agent_orchestrator.transition_task(
            db,
            task_id=task_id,
            action=action,
            actor_user_id=current_user.id,
            reason=reason,
        )
    except TaskTransitionError as exc:
        raise api_error("invalid_state_transition", exc.reason, 422) from None
    db.commit()
    return TaskActionOut(site_id=site_id, task_id=task.id, status=task.status)


@router.post("/agent/tasks/{task_id}/approve", response_model=TaskActionOut)
def approve_task(
    site_id: uuid.UUID,
    task_id: uuid.UUID,
    body: TaskActionRequest | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TaskActionOut:
    return _transition(
        site_id=site_id,
        task_id=task_id,
        action="approve",
        reason=body.reason if body else None,
        needs_reason=False,
        current_user=current_user,
        db=db,
    )


@router.post("/agent/tasks/{task_id}/dismiss", response_model=TaskActionOut)
def dismiss_task(
    site_id: uuid.UUID,
    task_id: uuid.UUID,
    body: TaskActionRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TaskActionOut:
    return _transition(
        site_id=site_id,
        task_id=task_id,
        action="dismiss",
        reason=body.reason,
        needs_reason=True,
        current_user=current_user,
        db=db,
    )


@router.post("/agent/tasks/{task_id}/complete", response_model=TaskActionOut)
def complete_task(
    site_id: uuid.UUID,
    task_id: uuid.UUID,
    body: TaskActionRequest | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TaskActionOut:
    return _transition(
        site_id=site_id,
        task_id=task_id,
        action="complete",
        reason=None,
        needs_reason=False,
        current_user=current_user,
        db=db,
    )


@router.post("/agent/tasks/{task_id}/block", response_model=TaskActionOut)
def block_task(
    site_id: uuid.UUID,
    task_id: uuid.UUID,
    body: TaskActionRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TaskActionOut:
    return _transition(
        site_id=site_id,
        task_id=task_id,
        action="block",
        reason=body.reason,
        needs_reason=True,
        current_user=current_user,
        db=db,
    )


@router.post("/agent/tasks/{task_id}/reopen", response_model=TaskActionOut)
def reopen_task(
    site_id: uuid.UUID,
    task_id: uuid.UUID,
    body: TaskActionRequest | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TaskActionOut:
    return _transition(
        site_id=site_id,
        task_id=task_id,
        action="reopen",
        reason=None,
        needs_reason=False,
        current_user=current_user,
        db=db,
    )


@router.post("/agent/tasks/batch-approve", response_model=BatchApproveOut)
def batch_approve(
    site_id: uuid.UUID,
    body: BatchApproveRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BatchApproveOut:
    if db.get(Site, site_id) is None:
        raise api_error("not_found", "Site not found", 404)
    check_rate_limit(
        "approvals", str(current_user.id), limit=APPROVAL_PER_USER_PER_MINUTE, window_seconds=60
    )
    items: list[BatchItemResult] = []
    for task_id in body.ids:
        try:
            task = agent_orchestrator.transition_task(
                db,
                task_id=task_id,
                action="approve",
                actor_user_id=current_user.id,
            )
            items.append(BatchItemResult(task_id=task_id, ok=True, status=task.status))
        except TaskTransitionError as exc:
            # 逐条迁移、逐条审计；单条失败不阻断批次
            items.append(BatchItemResult(task_id=task_id, ok=False, error=exc.reason))
    db.commit()
    return BatchApproveOut(site_id=site_id, items=items)
