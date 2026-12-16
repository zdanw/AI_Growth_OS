"""D18 source polymorphism helpers for agent_tasks."""

from __future__ import annotations

import uuid

from app.models import AgentTask
from app.models.agent_ops import AGENT_TASK_TYPES

SOURCE_SEO = "seo_finding"
SOURCE_GEO = "geo_finding"

GEO_TASK_TYPES = frozenset(
    {"geo_mention_brief", "geo_citation_brief", "geo_competitor_brief"}
)
SEO_EXTENDED_TASK_TYPES = frozenset(
    {
        "suggestion_brief",
        "content_update_plan",
        "observation_checklist",
        "backlink_need_brief",
        "backlink_opportunity_brief",
    }
)

RULE_TO_TASK_TYPE = {
    "R4-LINK-NEED-001": "backlink_need_brief",
    "R4-LINK-GAP-001": "backlink_opportunity_brief",
    "GEO-MENTION-001": "geo_mention_brief",
    "GEO-CITE-VIS-001": "geo_citation_brief",
    "GEO-CITE-CONV-001": "geo_citation_brief",
    "GEO-COMP-MENTION-001": "geo_competitor_brief",
}


def resolve_seo_finding_id(task: AgentTask) -> uuid.UUID | None:
    """ERRATA-1: coalesce(seo_finding_id, finding_id)."""
    return task.seo_finding_id or task.finding_id


def resolve_geo_finding_id(task: AgentTask) -> uuid.UUID | None:
    return task.geo_finding_id


def is_geo_task(task: AgentTask) -> bool:
    return (task.source_kind or SOURCE_SEO) == SOURCE_GEO


def default_task_type_for_rule(rule_id: str, fallback: str = "suggestion_brief") -> str:
    return RULE_TO_TASK_TYPE.get(rule_id, fallback)


__all__ = [
    "AGENT_TASK_TYPES",
    "GEO_TASK_TYPES",
    "RULE_TO_TASK_TYPE",
    "SEO_EXTENDED_TASK_TYPES",
    "SOURCE_GEO",
    "SOURCE_SEO",
    "default_task_type_for_rule",
    "is_geo_task",
    "resolve_geo_finding_id",
    "resolve_seo_finding_id",
]
