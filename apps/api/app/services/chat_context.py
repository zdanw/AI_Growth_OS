"""Chat context assembler (CHAT_CONTEXT_CONTRACT §1–§2, frozen)."""

from __future__ import annotations

import hashlib
import json
import math
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.llm.prompts import build_chat_system_prompt, wrap_untrusted_content
from app.models import AgentTask, BusinessProfile, DiagnosisFinding, DiagnosisRun
from app.services import values_read

# Token budgets (frozen §2). Trim order on overflow: history → findings → LPV.
BUDGET_SYSTEM = 800
BUDGET_SITE = 300
BUDGET_LPV = 1200
BUDGET_FINDINGS = 1500
BUDGET_HISTORY = 2000
BUDGET_CURRENT = 4000
BUDGET_TOTAL = 9800

FINDINGS_MAX = 10
LPV_TOP_N = 20
HISTORY_ROUNDS = 6

# Deterministic LPV-dependency classifier (frozen §5: 409 only on LPV paths).
LPV_DEPENDENT_PATTERN = re.compile(
    r"(主榜|价值|lpv|排名|landing\s*page|页面价值|掉榜|上榜)",
    re.IGNORECASE,
)

DEFAULT_CHANNEL = values_read.DEFAULT_CHANNEL
DEFAULT_WINDOW_DAYS = values_read.DEFAULT_WINDOW_DAYS

_HIST_BUDGET_TAIL = BUDGET_HISTORY


def estimate_tokens(text: str) -> int:
    """Cheap deterministic estimate: CJK chars ≈ 1 token, others ≈ 4 chars/token."""
    if not text:
        return 0
    cjk = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
    return cjk + math.ceil((len(text) - cjk) / 4)


def is_lpv_dependent_question(question: str) -> bool:
    return bool(LPV_DEPENDENT_PATTERN.search(question or ""))


@dataclass
class ChatContextBlock:
    name: str
    text: str

    @property
    def tokens(self) -> int:
        return estimate_tokens(self.text)


@dataclass
class ChatContext:
    system_prompt: str
    blocks: list[ChatContextBlock] = field(default_factory=list)
    history: list[dict[str, str]] = field(default_factory=list)
    current_message: str = ""
    lpv_available: bool = True
    lpv_snapshot_id: uuid.UUID | None = None
    fingerprint: str = ""

    def provider_messages(self) -> list[dict[str, str]]:
        messages: list[dict[str, str]] = [{"role": "system", "content": self.system_prompt}]
        for block in self.blocks:
            messages.append({"role": "system", "content": f"[{block.name}]\n{block.text}"})
        messages.extend(self.history)
        messages.append({"role": "user", "content": self.current_message})
        return messages


def _site_summary(site, profile) -> str:
    lines = [f"站点：{site.name}（{site.domain}）", f"时区：{site.timezone}；币种：{site.currency}"]
    if profile is not None:
        raw = getattr(profile, "profile_json", None) or {}
        business_type = raw.get("business_type") or raw.get("businessType")
        audience = raw.get("target_audience") or raw.get("targetAudience")
        if business_type:
            lines.append(f"业务类型：{business_type}")
        if audience:
            lines.append(f"目标受众：{audience}")
    return "\n".join(lines)


def _lpv_block(rows: list) -> str:
    lines = ["LPV 主榜（Top，rankable，realized）："]
    for idx, row in enumerate(rows, start=1):
        url = row.canonical_url
        value = row.landing_page_realized_value
        currency = row.value_currency
        lines.append(
            f"{idx}. {url} | realized_value={value} {currency} | "
            f"status={row.landing_page_realized_value_status}"
        )
    return "\n".join(lines)


def _findings_block(findings: list[DiagnosisFinding]) -> list[str]:
    lines = [f"最近一次诊断 findings（按因果链层排序，{len(findings)} 条）："]
    for idx, f in enumerate(findings, start=1):
        lines.append(
            f"{idx}. [层{f.causal_layer}/{f.severity}/{f.status}] {f.rule_id}: {f.title}"
        )
        lines.append(f"   detail: {f.detail}")
        # Evidence may quote crawled page text → untrusted wrapping (contract §5).
        lines.append(
            "   evidence: "
            + wrap_untrusted_content(json.dumps(f.evidence, ensure_ascii=False))
        )
    return lines


def _agent_task_counts_block(counts: dict[str, int]) -> str:
    parts = [f"{status}={n}" for status, n in sorted(counts.items())]
    return "Agent 任务状态统计（仅计数）：" + ("；".join(parts) if parts else "无任务")


def _trim_to_budget(text: str, budget: int) -> str:
    """Drop oldest lines first until within budget (line-level, deterministic)."""
    lines = text.split("\n")
    while lines and estimate_tokens("\n".join(lines)) > budget:
        lines.pop(0)
    return "\n".join(lines)


def load_site_context_parts(
    db: Session,
    *,
    site_id: uuid.UUID,
    channel: str = DEFAULT_CHANNEL,
    window_days: int = DEFAULT_WINDOW_DAYS,
) -> dict[str, object]:
    """Load whitelist sources; returns raw parts for assembly + tests."""
    head = values_read.get_site_value_head(
        db, site_id=site_id, channel=channel, window_days=window_days
    )
    lpv_rows: list = []
    lpv_available = False
    lpv_stale = False
    lpv_snapshot_id: uuid.UUID | None = None
    if head is not None and head.is_stale:
        lpv_stale = True
    elif head is not None and head.current_snapshot_id is not None:
        lpv_snapshot_id = head.current_snapshot_id
        pairs, _ = values_read.list_page_value_rows(
            db,
            site_id=site_id,
            channel=channel,
            window_days=window_days,
            only_rankable=True,
            limit=LPV_TOP_N,
            cursor=None,
        )
        lpv_rows = [row for row, _stale in pairs]
        lpv_available = bool(lpv_rows)

    latest_run_id = db.scalar(
        select(DiagnosisRun.id)
        .where(DiagnosisRun.site_id == site_id, DiagnosisRun.status == "complete")
        .order_by(DiagnosisRun.created_at.desc())
        .limit(1)
    )
    findings: list[DiagnosisFinding] = []
    if latest_run_id is not None:
        findings = list(
            db.scalars(
                select(DiagnosisFinding)
                .where(
                    DiagnosisFinding.site_id == site_id,
                    DiagnosisFinding.run_id == latest_run_id,
                    DiagnosisFinding.status.in_(["open", "acknowledged", "blocked", "insufficient_data"]),
                )
                .order_by(DiagnosisFinding.causal_layer.asc(), DiagnosisFinding.id)
                .limit(FINDINGS_MAX)
            ).all()
        )

    counts_rows = db.execute(
        select(AgentTask.status, func.count(AgentTask.id))
        .where(AgentTask.site_id == site_id)
        .group_by(AgentTask.status)
    ).all()
    task_counts = {status: int(n) for status, n in counts_rows}

    return {
        "lpv_rows": lpv_rows,
        "lpv_available": lpv_available,
        "lpv_stale": lpv_stale,
        "lpv_snapshot_id": lpv_snapshot_id,
        "findings": findings,
        "agent_task_counts": task_counts,
    }


def assemble_chat_context(
    db: Session,
    *,
    site,
    profile,
    user_message: str,
    history: list[dict[str, str]],
    channel: str = DEFAULT_CHANNEL,
    window_days: int = DEFAULT_WINDOW_DAYS,
) -> ChatContext:
    """Assemble blocks under frozen budgets; compute context fingerprint."""
    parts = load_site_context_parts(
        db, site_id=site.id, channel=channel, window_days=window_days
    )

    site_block_text = _trim_to_budget(_site_summary(site, profile), BUDGET_SITE)

    lpv_available = bool(parts["lpv_available"])
    lpv_text = ""
    if lpv_available:
        lpv_text = _trim_to_budget(_lpv_block(parts["lpv_rows"]), BUDGET_LPV)
        if not lpv_text:
            lpv_available = False

    findings_lines = _findings_block(parts["findings"])
    findings_text = ""
    if len(findings_lines) > 1:
        findings_text = _trim_to_budget("\n".join(findings_lines), BUDGET_FINDINGS)

    tasks_text = ""
    if parts["agent_task_counts"]:
        tasks_text = _agent_task_counts_block(parts["agent_task_counts"])

    trimmed_history: list[dict[str, str]] = []
    history_tokens = 0
    for msg in reversed(history[-HISTORY_ROUNDS * 2 :]):
        t = estimate_tokens(msg.get("content", ""))
        if history_tokens + t > _HIST_BUDGET_TAIL:
            break
        trimmed_history.insert(0, msg)
        history_tokens += t

    blocks: list[ChatContextBlock] = [
        ChatContextBlock("站点摘要", site_block_text)
    ]
    if lpv_available:
        blocks.append(ChatContextBlock("LPV 主榜", lpv_text))
    if findings_text:
        blocks.append(ChatContextBlock("诊断 findings", findings_text))
    if tasks_text:
        blocks.append(ChatContextBlock("Agent 任务", tasks_text))

    system_prompt = build_chat_system_prompt(
        lpv_available=lpv_available, question=user_message
    )

    fingerprint_payload = json.dumps(
        {
            "system": system_prompt,
            "blocks": [(b.name, b.text) for b in blocks],
            "history": trimmed_history,
            "current": user_message,
            "lpv_snapshot_id": str(parts.get("lpv_snapshot_id"))
            if parts.get("lpv_snapshot_id")
            else None,
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    fingerprint = hashlib.sha256(fingerprint_payload.encode("utf-8")).hexdigest()

    return ChatContext(
        system_prompt=system_prompt,
        blocks=blocks,
        history=trimmed_history,
        current_message=user_message,
        lpv_available=lpv_available,
        lpv_snapshot_id=parts.get("lpv_snapshot_id"),
        fingerprint=fingerprint,
    )


def load_chat_history(db: Session, *, session_id: uuid.UUID) -> list[dict[str, str]]:
    """Recent persisted messages (asc) for history assembly."""
    from app.models import ChatMessage

    rows = list(
        db.scalars(
            select(ChatMessage)
            .where(ChatMessage.session_id == session_id)
            .order_by(ChatMessage.seq.desc())
            .limit(HISTORY_ROUNDS * 2)
        ).all()
    )
    rows.reverse()
    history: list[dict[str, str]] = []
    for row in rows:
        content = row.content or ""
        if row.role == "assistant" and row.claims_json:
            answer = (row.claims_json or {}).get("answer") or content
        else:
            answer = content
        history.append({"role": row.role, "content": answer})
    return history


__all__ = [
    "BUDGET_TOTAL",
    "ChatContext",
    "assemble_chat_context",
    "estimate_tokens",
    "is_lpv_dependent_question",
    "load_chat_history",
    "load_site_context_parts",
]
