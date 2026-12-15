"""Diagnosis rule base types — 15-field RuleSpec + evaluation context (Task 5).

Concrete R1/R2/R3 rule bodies live in later tasks; this module only defines the
framework contract.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Sequence

if TYPE_CHECKING:
    from app.models import DiagnosisRun

CAUSAL_LAYER_MIN = 1
CAUSAL_LAYER_MAX = 6


class RuleSpecError(ValueError):
    """Invalid rule specification (missing/illegal 15-field values)."""


@dataclass(frozen=True)
class FindingSpec:
    """Injectable finding draft produced by rules / stub engines."""

    finding_identity_hash: str
    rule_id: str
    causal_layer: int
    severity: str
    title: str
    detail: str
    evidence: dict[str, Any]
    status: str = "open"
    blocked_reason: str | None = None


@dataclass(frozen=True)
class RuleSpec:
    """Authoritative 15-field rule specification (AI_DIAGNOSIS_RULES §2)."""

    rule_id: str
    causal_layer: int
    required_sources: tuple[str, ...]
    input_fields: tuple[str, ...]
    query_semantics: str
    time_window: str
    threshold: dict[str, Any]
    threshold_config: tuple[str, ...]
    minimum_sample: int
    data_quality_gate: str | None
    severity: str
    evidence_schema: dict[str, Any]
    finding_identity: str
    suggestion_template: str
    limitations: str

    def __post_init__(self) -> None:
        if not self.rule_id:
            raise RuleSpecError("rule_id is required")
        if not (CAUSAL_LAYER_MIN <= int(self.causal_layer) <= CAUSAL_LAYER_MAX):
            raise RuleSpecError(
                f"causal_layer must be in "
                f"{CAUSAL_LAYER_MIN}..{CAUSAL_LAYER_MAX}, got {self.causal_layer}"
            )
        if int(self.minimum_sample) < 1:
            raise RuleSpecError("minimum_sample must be >= 1")
        if not self.limitations:
            raise RuleSpecError("limitations must be non-empty")
        if not self.suggestion_template:
            raise RuleSpecError("suggestion_template must be non-empty")
        if not self.finding_identity:
            raise RuleSpecError("finding_identity must be non-empty")


@dataclass(frozen=True)
class RuleContext:
    """Read-only evaluation context: frozen snapshot + published rule config."""

    run: "DiagnosisRun"
    snapshot: dict[str, Any]
    config_json: dict[str, Any]

    def rule_config(self, rule_id: str) -> dict[str, Any]:
        rules = (self.config_json or {}).get("rules") or {}
        raw = rules.get(rule_id)
        return dict(raw) if isinstance(raw, dict) else {}

    def rule_enabled(self, rule_id: str) -> bool:
        cfg = self.rule_config(rule_id)
        if not cfg and rule_id not in ((self.config_json or {}).get("rules") or {}):
            # Absent entry defaults to enabled for framework/test rules.
            return True
        return bool(cfg.get("enabled", True))


class DiagnosisRule(ABC):
    """Base class for diagnosis rules. Subclasses must set ``spec``."""

    spec: RuleSpec

    def candidate_count(self, ctx: RuleContext) -> int:
        """Override when minimum_sample gate should inspect a candidate set."""
        return self.spec.minimum_sample

    @abstractmethod
    def evaluate(self, ctx: RuleContext) -> Sequence[FindingSpec]:
        """Produce findings from the frozen snapshot (may raise → A6)."""


__all__ = [
    "CAUSAL_LAYER_MAX",
    "CAUSAL_LAYER_MIN",
    "DiagnosisRule",
    "FindingSpec",
    "RuleContext",
    "RuleSpec",
    "RuleSpecError",
]
