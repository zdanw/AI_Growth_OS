"""SQLAlchemy models matching apps/api/docs/DATA_DICTIONARY.md + PHASE2."""

from app.db import Base
from app.models.core import (
    GoogleCredential,
    OAuthState,
    Site,
    SiteGoogleBinding,
    User,
)
from app.models.config_graph import (
    BusinessProfile,
    IdentityRuleVersion,
    MoneyPage,
    SiteConfigVersion,
    UrlIdentity,
    UrlMatchIssue,
    UrlRelation,
    UrlRelationVersion,
)
from app.models.gsc import GscPageDaily, GscQueryDaily, GscQueryPageDaily
from app.models.ga4 import (
    Ga4AttributionRevision,
    Ga4ConversionDaily,
    Ga4DedupeAttribution,
    Ga4DedupeScopeCoverageHead,
    Ga4DedupeScopeProof,
    Ga4DefinitionDateStatus,
    Ga4LandingEventDaily,
    Ga4LandingEventRaw,
    Ga4RecomputeOutbox,
)
from app.models.coverage import SourceDateCoverage, SourceDateCoverageHistory
from app.models.value import (
    PageValueRow,
    PageValueSnapshot,
    SiteValueHead,
    ValueRecomputeQueue,
)
from app.models.ops import AuditEvent, CrawlJob, CrawlUrl, SyncJob
from app.models.llm import LlmReservation, LlmUsageEvent
from app.models.diagnosis import (
    DiagnosisFinding,
    DiagnosisRuleConfigVersion,
    DiagnosisRun,
)
from app.models.chat import ChatMessage, ChatSession
from app.models.agent_ops import AgentTask
from app.models.backlinks import (
    BacklinkCompetitorSet,
    BacklinkCoverage,
    BacklinkEdge,
    BacklinkImportJob,
    BacklinkImportScope,
    BacklinkPageObservation,
)
from app.models.geo import (
    GeoCitationVerificationEvent,
    GeoCollectionSlot,
    GeoFinding,
    GeoMetricSnapshot,
    GeoParseJob,
    GeoQuestionBank,
    GeoQuestionBankVersion,
    GeoRawAnswer,
    GeoRun,
    GeoSlotStatusEvent,
)

__all__ = [
    "Base",
    "User",
    "Site",
    "GoogleCredential",
    "SiteGoogleBinding",
    "OAuthState",
    "IdentityRuleVersion",
    "UrlRelationVersion",
    "SiteConfigVersion",
    "BusinessProfile",
    "MoneyPage",
    "UrlIdentity",
    "UrlRelation",
    "UrlMatchIssue",
    "GscPageDaily",
    "GscQueryDaily",
    "GscQueryPageDaily",
    "Ga4LandingEventDaily",
    "Ga4ConversionDaily",
    "Ga4LandingEventRaw",
    "Ga4DedupeAttribution",
    "Ga4AttributionRevision",
    "Ga4RecomputeOutbox",
    "ValueRecomputeQueue",
    "Ga4DefinitionDateStatus",
    "SourceDateCoverage",
    "SourceDateCoverageHistory",
    "Ga4DedupeScopeProof",
    "Ga4DedupeScopeCoverageHead",
    "SiteValueHead",
    "PageValueSnapshot",
    "PageValueRow",
    "SyncJob",
    "CrawlJob",
    "CrawlUrl",
    "AuditEvent",
    "LlmUsageEvent",
    "LlmReservation",
    "DiagnosisRuleConfigVersion",
    "DiagnosisRun",
    "DiagnosisFinding",
    "ChatSession",
    "ChatMessage",
    "AgentTask",
    "BacklinkImportScope",
    "BacklinkImportJob",
    "BacklinkEdge",
    "BacklinkPageObservation",
    "BacklinkCoverage",
    "BacklinkCompetitorSet",
    "GeoQuestionBank",
    "GeoQuestionBankVersion",
    "GeoRun",
    "GeoCollectionSlot",
    "GeoSlotStatusEvent",
    "GeoParseJob",
    "GeoRawAnswer",
    "GeoCitationVerificationEvent",
    "GeoMetricSnapshot",
    "GeoFinding",
]
