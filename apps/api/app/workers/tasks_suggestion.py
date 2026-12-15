"""ARQ jobs for the agent module: suggestion generation (T11) + Manager
orchestration wake (T14, AGENT_TASK_CONTRACT §7)."""

from __future__ import annotations

import uuid

from app.db import get_session_factory
from app.services import agent_orchestrator


async def suggestion_job(ctx: dict, task_id: str) -> dict:
    """Run suggestion generation in its own DB session."""
    session = get_session_factory()()
    try:
        return agent_orchestrator.run_suggestion_generation(
            session, task_id=uuid.UUID(task_id), owner="arq"
        )
    finally:
        session.close()


async def manager_orchestration_job(ctx: dict, run_id: str) -> dict:
    """Manager batch draft wake — independent retry, idempotent per run_id."""
    session = get_session_factory()()
    try:
        return agent_orchestrator.run_manager_orchestration(
            session, run_id=uuid.UUID(run_id), owner="arq"
        )
    finally:
        session.close()


__all__ = ["manager_orchestration_job", "suggestion_job"]
