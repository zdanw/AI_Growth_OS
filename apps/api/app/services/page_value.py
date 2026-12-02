"""Landing-page value (LPV) calculation with revision-aware input manifests (Task 13)."""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import (
    Ga4AttributionRevision,
    Ga4ConversionDaily,
    Ga4DefinitionDateStatus,
    IdentityRuleVersion,
    PageValueRow,
    PageValueSnapshot,
    Site,
    SiteConfigVersion,
    SiteGoogleBinding,
    SiteValueHead,
    SourceDateCoverage,
    UrlIdentity,
    UrlRelationVersion,
)
from app.services.coverage import (
    DATASET_GA4_LANDING_EVENT,
    DATASET_GSC_PAGE,
    content_fingerprint,
    rankable_day_statuses,
)
from app.services.site_config import load_config_version
from app.services.site_time import site_yesterday
from app.services.url_identity import upsert_identity
from app.services.url_relations import load_relation_version

CALCULATION_VERSION = "lpv-v1"

STATUS_KNOWN = "known"
STATUS_PARTIAL = "partial"
STATUS_UNKNOWN = "unknown"
STATUS_FAILED = "failed"
# Intermediate day marker only — inactive (def not effective) is skipped in window rollup.
STATUS_INACTIVE = "inactive"


_CHANNEL_GROUPS: dict[str, frozenset[str] | None] = {
    "all": None,
    "organic": frozenset({"Organic Search", "Organic Social"}),
    "google_organic": frozenset({"Organic Search"}),
}


class PageValueError(ValueError):
    """Invalid page-value inputs or computation failure."""


class PinnedVersionUnavailable(PageValueError):
    """A version pinned in the input manifest cannot be loaded."""


def fingerprint_manifest(manifest: dict[str, Any]) -> str:
    """Stable SHA-256 over the canonical input_manifest JSON."""
    payload = json.dumps(
        _canonicalize(manifest),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def normalize_reason_codes(reasons: list[Any] | None) -> list[str]:
    """OpenAPI ``reasons: string[]`` — dict → ``code``, plain str kept; dedupe."""
    out: list[str] = []
    for r in reasons or []:
        if isinstance(r, str):
            code = r
        elif isinstance(r, dict) and r.get("code") is not None:
            code = str(r["code"])
        else:
            continue
        if code not in out:
            out.append(code)
    return out


def _append_reason_code(reasons: list[str], code: str) -> None:
    if code not in reasons:
        reasons.append(code)


def _canonicalize(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _canonicalize(value[k]) for k in sorted(value, key=str)}
    if isinstance(value, (list, tuple)):
        return [_canonicalize(v) for v in value]
    if isinstance(value, (uuid.UUID, date, datetime, Decimal)):
        return str(value)
    return value


def channel_groups_for(channel: str) -> frozenset[str] | None:
    if channel not in _CHANNEL_GROUPS:
        raise PageValueError(f"Unsupported LPV channel: {channel!r}")
    return _CHANNEL_GROUPS[channel]


def window_dates(*, end_date: date, window_days: int) -> list[date]:
    if window_days < 1:
        raise PageValueError("window_days must be >= 1")
    start = end_date - timedelta(days=window_days - 1)
    out: list[date] = []
    cur = start
    while cur <= end_date:
        out.append(cur)
        cur += timedelta(days=1)
    return out


def _parse_def_date(raw: Any) -> date | None:
    if raw is None or raw == "":
        return None
    if isinstance(raw, date):
        return raw
    return date.fromisoformat(str(raw)[:10])


def applicable_definitions_for_day(
    definitions: list[dict[str, Any]], day: date
) -> list[dict[str, Any]]:
    """Definitions enabled in the pinned config snapshot and effective on ``day``."""
    out: list[dict[str, Any]] = []
    for d in definitions:
        ef = _parse_def_date(d.get("effective_from"))
        et = _parse_def_date(d.get("effective_to"))
        if ef is not None and day < ef:
            continue
        if et is not None and day > et:
            continue
        out.append(d)
    return out


def _definition_necessary(d: dict[str, Any]) -> bool:
    # Default: all applicable definitions are necessary unless explicitly false.
    return d.get("necessary", True) is not False


@dataclass(frozen=True)
class PinnedInputs:
    config: SiteConfigVersion
    identity: IdentityRuleVersion
    relation: UrlRelationVersion
    binding: SiteGoogleBinding
    definitions: list[dict[str, Any]]
    rules: dict[str, Any]
    algorithm_version: str


def resolve_pinned_inputs(db: Session, manifest: dict[str, Any]) -> PinnedInputs:
    """Load every version pinned in ``manifest``; never fall back to current."""
    site_id = uuid.UUID(str(manifest["site_id"]))
    config_version = int(manifest["config_version"])
    identity_rules_version = int(manifest["identity_rules_version"])
    url_relation_version = int(manifest["url_relation_version"])
    ga4_binding_id = uuid.UUID(str(manifest["ga4_binding_id"]))
    ga4_binding_version = int(manifest["ga4_binding_version"])
    algorithm_version = str(manifest["normalization_algorithm_version"])

    config = db.scalar(
        select(SiteConfigVersion).where(
            SiteConfigVersion.site_id == site_id,
            SiteConfigVersion.version == config_version,
        )
    )
    if config is None:
        raise PinnedVersionUnavailable(
            f"Pinned site_config_version unavailable: site={site_id} version={config_version}"
        )

    identity = db.scalar(
        select(IdentityRuleVersion).where(
            IdentityRuleVersion.site_id == site_id,
            IdentityRuleVersion.version == identity_rules_version,
        )
    )
    if identity is None:
        raise PinnedVersionUnavailable(
            f"Pinned identity_rules_version unavailable: site={site_id} "
            f"version={identity_rules_version}"
        )

    try:
        load_relation_version(db, site_id=site_id, version=url_relation_version)
    except LookupError as exc:
        raise PinnedVersionUnavailable(str(exc)) from exc
    relation = db.scalar(
        select(UrlRelationVersion).where(
            UrlRelationVersion.site_id == site_id,
            UrlRelationVersion.version == url_relation_version,
        )
    )
    if relation is None:
        raise PinnedVersionUnavailable(
            f"Pinned url_relation_version unavailable: site={site_id} "
            f"version={url_relation_version}"
        )

    binding = db.scalar(
        select(SiteGoogleBinding).where(
            SiteGoogleBinding.id == ga4_binding_id,
            SiteGoogleBinding.site_id == site_id,
            SiteGoogleBinding.binding_version == ga4_binding_version,
        )
    )
    if binding is None:
        raise PinnedVersionUnavailable(
            f"Pinned ga4 binding unavailable: id={ga4_binding_id} "
            f"version={ga4_binding_version}"
        )

    # Ensure algorithm pin matches identity row (no silent upgrade).
    if identity.normalization_algorithm_version != algorithm_version:
        raise PinnedVersionUnavailable(
            "normalization_algorithm_version does not match pinned identity rules"
        )
    # Touch config snapshot via loader (raises if missing — already checked).
    snap = load_config_version(db, site_id=site_id, version=config_version)
    definitions = list(snap.get("conversion_definitions") or [])
    return PinnedInputs(
        config=config,
        identity=identity,
        relation=relation,
        binding=binding,
        definitions=definitions,
        rules=dict(identity.rules_json),
        algorithm_version=algorithm_version,
    )


def _lock_manifest_inputs(
    db: Session, *, site_id: uuid.UUID, days: list[date]
) -> None:
    """Lock related rows so manifest assembly is a consistent snapshot."""
    db.scalar(select(Site).where(Site.id == site_id).with_for_update())
    # Share-lock version heads / coverage / revisions that feed the manifest.
    _ = db.scalars(
        select(SiteConfigVersion)
        .where(SiteConfigVersion.site_id == site_id)
        .with_for_update()
    ).all()
    _ = db.scalars(
        select(IdentityRuleVersion)
        .where(IdentityRuleVersion.site_id == site_id)
        .with_for_update()
    ).all()
    _ = db.scalars(
        select(UrlRelationVersion)
        .where(UrlRelationVersion.site_id == site_id)
        .with_for_update()
    ).all()
    _ = db.scalars(
        select(Ga4AttributionRevision)
        .where(Ga4AttributionRevision.site_id == site_id)
        .with_for_update()
    ).all()
    if days:
        _ = db.scalars(
            select(SourceDateCoverage)
            .where(
                SourceDateCoverage.site_id == site_id,
                SourceDateCoverage.date.in_(days),
            )
            .with_for_update()
        ).all()


def _coverage_block(
    db: Session,
    *,
    site_id: uuid.UUID,
    source: str,
    dataset: str,
    days: list[date],
) -> dict[str, Any]:
    rows = db.scalars(
        select(SourceDateCoverage).where(
            SourceDateCoverage.site_id == site_id,
            SourceDateCoverage.source == source,
            SourceDateCoverage.dataset == dataset,
            SourceDateCoverage.date.in_(days),
        )
    ).all()
    generations: dict[str, int] = {}
    parts: dict[str, Any] = {}
    for row in rows:
        key = row.date.isoformat()
        generations[key] = int(row.coverage_generation)
        parts[key] = {
            "generation": int(row.coverage_generation),
            "status": row.status,
            "content_fingerprint": row.content_fingerprint,
            "ga4_binding_id": str(row.ga4_binding_id) if row.ga4_binding_id else None,
            "ga4_binding_version": row.ga4_binding_version,
        }
    return {
        "generations": generations,
        "fingerprint": content_fingerprint(parts) if parts else content_fingerprint({}),
    }


def build_input_manifest(
    db: Session,
    *,
    site_id: uuid.UUID,
    channel: str,
    window_days: int,
    end_date: date,
) -> dict[str, Any]:
    """Assemble a consistent input_manifest under row locks (no cross-txn splice)."""
    channel_groups_for(channel)  # validate
    days = window_dates(end_date=end_date, window_days=window_days)
    _lock_manifest_inputs(db, site_id=site_id, days=days)

    config = db.scalar(
        select(SiteConfigVersion)
        .where(SiteConfigVersion.site_id == site_id)
        .order_by(SiteConfigVersion.version.desc())
        .limit(1)
    )
    if config is None:
        raise PageValueError(f"No site_config_version for site {site_id}")

    identity = db.scalar(
        select(IdentityRuleVersion).where(
            IdentityRuleVersion.site_id == site_id,
            IdentityRuleVersion.version == config.identity_rules_version,
        )
    )
    if identity is None:
        raise PinnedVersionUnavailable(
            f"identity_rules_version {config.identity_rules_version} missing for site {site_id}"
        )

    relation_version = db.scalar(
        select(func.coalesce(func.max(UrlRelationVersion.version), 0)).where(
            UrlRelationVersion.site_id == site_id
        )
    )
    if not relation_version:
        # Relation v1 is created at site/config init; the read path never writes.
        raise PinnedVersionUnavailable(
            f"No url_relation_version for site {site_id}; initialize site config"
        )

    definitions = list(
        (config.snapshot_json or {}).get("conversion_definitions") or []
    )
    revisions: dict[str, int] = {}
    for d in definitions:
        def_id = uuid.UUID(str(d["id"]))
        rev = db.scalar(
            select(Ga4AttributionRevision).where(
                Ga4AttributionRevision.site_id == site_id,
                Ga4AttributionRevision.conversion_definition_id == def_id,
                Ga4AttributionRevision.config_version == config.version,
            )
        )
        revisions[str(def_id)] = int(rev.revision) if rev is not None else 0

    manifest: dict[str, Any] = {
        "site_id": str(site_id),
        "channel": channel,
        "window_days": window_days,
        "end_date": end_date.isoformat(),
        "config_version": int(config.version),
        "ga4_binding_id": str(config.ga4_binding_id),
        "ga4_binding_version": int(config.ga4_binding_version),
        "identity_rules_version": int(config.identity_rules_version),
        "normalization_algorithm_version": identity.normalization_algorithm_version,
        "url_relation_version": int(relation_version),
        "calculation_version": CALCULATION_VERSION,
        "attribution_revision_by_definition": revisions,
        "source_coverage": {
            "gsc_page": _coverage_block(
                db, site_id=site_id, source="gsc", dataset=DATASET_GSC_PAGE, days=days
            ),
            "ga4_landing_event": _coverage_block(
                db,
                site_id=site_id,
                source="ga4",
                dataset=DATASET_GA4_LANDING_EVENT,
                days=days,
            ),
            "crawl": _coverage_block(
                db, site_id=site_id, source="crawl", dataset="crawl", days=days
            ),
        },
    }
    return manifest


def definition_revisions_vector(manifest: dict[str, Any]) -> dict[str, Any]:
    return {
        "config_version": int(manifest["config_version"]),
        "definitions": dict(manifest.get("attribution_revision_by_definition") or {}),
    }


def _rollup_statuses(statuses: list[str]) -> str:
    """Roll up page-day statuses; inactive (def not effective) days are skipped."""
    active = [s for s in statuses if s != STATUS_INACTIVE]
    if not active:
        return STATUS_UNKNOWN
    if any(s == STATUS_FAILED for s in active):
        return STATUS_FAILED
    if any(s == STATUS_PARTIAL for s in active):
        return STATUS_PARTIAL
    if any(s == STATUS_UNKNOWN for s in active):
        # Missing evaluation evidence on an applicable day → at least partial.
        return STATUS_PARTIAL
    if all(s == STATUS_KNOWN for s in active):
        return STATUS_KNOWN
    return STATUS_PARTIAL


def page_day_status(
    *,
    applicable_defs: list[dict[str, Any]],
    status_by_def: dict[uuid.UUID, Ga4DefinitionDateStatus | None],
    currency_mismatch: bool,
    applicability_unknown: bool = False,
) -> str:
    """Map definition-day evidence + currency to page-day LPV status.

    ``Ga4DefinitionDateStatus.status`` uses complete|partial|failed; page layer
    maps all-complete → known. No applicable defs → ``inactive`` (not missing).
    """
    if applicability_unknown:
        return STATUS_UNKNOWN
    if not applicable_defs:
        # Def not effective this day — do not treat as missing evidence.
        return STATUS_INACTIVE

    has_partial = False
    has_failed_necessary = False
    missing = False
    for d in applicable_defs:
        def_id = uuid.UUID(str(d["id"]))
        row = status_by_def.get(def_id)
        if row is None:
            missing = True
            continue
        # definition_date_status uses complete|partial|failed
        if row.status == "failed" and _definition_necessary(d):
            has_failed_necessary = True
        elif row.status == "partial":
            has_partial = True
        elif row.status != "complete":
            has_partial = True

    if has_failed_necessary:
        return STATUS_FAILED
    if currency_mismatch:
        return STATUS_PARTIAL
    if missing:
        return STATUS_PARTIAL
    if has_partial:
        return STATUS_PARTIAL

    for d in applicable_defs:
        def_id = uuid.UUID(str(d["id"]))
        row = status_by_def.get(def_id)
        if row is None or row.status != "complete":
            return STATUS_PARTIAL
    return STATUS_KNOWN


def _pinned_revision_map(manifest: dict[str, Any]) -> dict[uuid.UUID, int]:
    raw = dict(manifest.get("attribution_revision_by_definition") or {})
    out: dict[uuid.UUID, int] = {}
    for key, value in raw.items():
        out[uuid.UUID(str(key))] = int(value)
    return out


def _row_matches_pinned_revision(
    row: Ga4ConversionDaily, pinned_revs: dict[uuid.UUID, int]
) -> bool:
    if row.conversion_definition_id not in pinned_revs:
        return False
    pinned = pinned_revs[row.conversion_definition_id]
    row_rev = int(row.attribution_revision) if row.attribution_revision is not None else 0
    return row_rev == pinned


def _coverage_status_map(
    db: Session, *, site_id: uuid.UUID, days: list[date]
) -> dict[tuple[str, date], str | None]:
    """Batch-load gsc_page / ga4_landing_event coverage status for the window."""
    if not days:
        return {}
    rows = db.execute(
        select(
            SourceDateCoverage.dataset,
            SourceDateCoverage.date,
            SourceDateCoverage.status,
        ).where(
            SourceDateCoverage.site_id == site_id,
            SourceDateCoverage.date.in_(days),
            SourceDateCoverage.dataset.in_(
                [DATASET_GSC_PAGE, DATASET_GA4_LANDING_EVENT]
            ),
        )
    ).all()
    return {(dataset, day): status for dataset, day, status in rows}


def _is_currency_mismatch(
    row: Ga4ConversionDaily, *, value_currency: str
) -> bool:
    if row.row_result_status == "currency_mismatch":
        return True
    if row.source_currency and row.source_currency.upper() != value_currency.upper():
        return True
    reasons = row.reasons or []
    for r in reasons:
        if r == "currency_mismatch":
            return True
        if isinstance(r, dict) and r.get("code") == "currency_mismatch":
            return True
    return False


def _resolve_identity(
    db: Session,
    *,
    site_id: uuid.UUID,
    pinned: PinnedInputs,
    raw_path: str,
    url_identity_id: uuid.UUID | None,
) -> UrlIdentity:
    if url_identity_id is not None:
        existing = db.get(UrlIdentity, url_identity_id)
        if existing is not None:
            return existing
    # Paths are often stored without scheme/host; build a URL for normalize.
    raw_url = raw_path
    if raw_path.startswith("/"):
        from app.services.url_identity import _host_only

        host = _host_only(str(pinned.rules.get("preferred_host") or "example.com"))
        raw_url = f"https://{host}{raw_path}"
    return upsert_identity(
        db,
        site_id=site_id,
        identity_rules_version=pinned.identity.version,
        raw_url=raw_url,
        rules=pinned.rules,
        algorithm_version=pinned.algorithm_version,
    )


@dataclass
class _PageAgg:
    canonical_url: str
    known_amount: Decimal
    partial_amount: Decimal
    day_statuses: list[str]
    reasons: list[str]
    currency_mismatch: bool
    value_currency: str
    days_rankable: list[bool]
    data_completeness: dict[str, Any]


def recompute_page_values(
    db: Session,
    *,
    site_id: uuid.UUID,
    channel: str,
    window_days: int,
    end_date: date | None = None,
    manifest: dict[str, Any] | None = None,
) -> PageValueSnapshot:
    """Compute a new immutable page_value snapshot from a pinned input_manifest."""
    site = db.get(Site, site_id)
    if site is None:
        raise PageValueError(f"Site {site_id} not found")
    # Default window end = yesterday in the site's calendar (today is incomplete).
    end = end_date or site_yesterday(site.timezone)
    if manifest is None:
        manifest = build_input_manifest(
            db,
            site_id=site_id,
            channel=channel,
            window_days=window_days,
            end_date=end,
        )
    else:
        # Historical / explicit pin path — still require versions to exist.
        if "end_date" in manifest:
            end = date.fromisoformat(str(manifest["end_date"]))
        manifest = dict(manifest)
        manifest.setdefault("calculation_version", CALCULATION_VERSION)
        if int(manifest.get("window_days", window_days)) != window_days:
            raise PageValueError("manifest.window_days mismatch")
        if str(manifest.get("channel", channel)) != channel:
            raise PageValueError("manifest.channel mismatch")

    if str(manifest.get("calculation_version")) != CALCULATION_VERSION:
        if (
            "calculation_version" in manifest
            and manifest["calculation_version"] != CALCULATION_VERSION
        ):
            raise PageValueError(
                f"Unsupported calculation_version: {manifest.get('calculation_version')!r}"
            )

    pinned = resolve_pinned_inputs(db, manifest)
    fp = fingerprint_manifest(manifest)
    days = window_dates(end_date=end, window_days=window_days)
    groups = channel_groups_for(channel)
    site_currency = site.currency
    pinned_revs = _pinned_revision_map(manifest)

    # Site-level: any applicable definition across the window?
    any_applicable = False
    for day in days:
        if applicable_definitions_for_day(pinned.definitions, day):
            any_applicable = True
            break

    rankable_map = rankable_day_statuses(db, site_id=site_id, days=days)
    coverage_map = _coverage_status_map(db, site_id=site_id, days=days)

    # Load conversion rows for window, constrained to pinned attribution revisions.
    conv_q = select(Ga4ConversionDaily).where(
        Ga4ConversionDaily.site_id == site_id,
        Ga4ConversionDaily.date.in_(days),
        Ga4ConversionDaily.config_version == pinned.config.version,
    )
    conv_rows = [
        r
        for r in db.scalars(conv_q).all()
        if _row_matches_pinned_revision(r, pinned_revs)
    ]
    if groups is not None:
        conv_rows = [r for r in conv_rows if r.channel_group in groups]

    status_rows = db.scalars(
        select(Ga4DefinitionDateStatus).where(
            Ga4DefinitionDateStatus.site_id == site_id,
            Ga4DefinitionDateStatus.date.in_(days),
            Ga4DefinitionDateStatus.config_version == pinned.config.version,
        )
    ).all()
    status_index: dict[tuple[date, uuid.UUID], Ga4DefinitionDateStatus] = {
        (r.date, r.conversion_definition_id): r for r in status_rows
    }

    pages: dict[uuid.UUID, _PageAgg] = {}

    def ensure_page(identity: UrlIdentity, value_currency: str) -> _PageAgg:
        agg = pages.get(identity.id)
        if agg is None:
            agg = _PageAgg(
                canonical_url=identity.normalized_url,
                known_amount=Decimal("0"),
                partial_amount=Decimal("0"),
                day_statuses=[],
                reasons=[],
                currency_mismatch=False,
                value_currency=value_currency,
                days_rankable=[],
                data_completeness={
                    "days": {},
                    "has_applicable_definitions": any_applicable,
                },
            )
            pages[identity.id] = agg
        return agg

    # Definition completeness only (no currency) — currency is per-page.
    site_day_def_status: dict[date, str] = {}
    site_day_reasons: dict[date, list[str]] = {}
    for day in days:
        applicable = applicable_definitions_for_day(pinned.definitions, day)
        by_def: dict[uuid.UUID, Ga4DefinitionDateStatus | None] = {
            uuid.UUID(str(d["id"])): status_index.get((day, uuid.UUID(str(d["id"]))))
            for d in applicable
        }
        st = page_day_status(
            applicable_defs=applicable,
            status_by_def=by_def,
            currency_mismatch=False,
            applicability_unknown=False,
        )
        # No enabled definitions anywhere in the window → unknown (not known+0).
        if not any_applicable:
            st = STATUS_UNKNOWN
        site_day_def_status[day] = st
        reasons: list[str] = []
        if st == STATUS_FAILED:
            _append_reason_code(reasons, "necessary_definition_failed")
        if st == STATUS_PARTIAL and any(v is None for v in by_def.values()):
            _append_reason_code(reasons, "missing_definition_date_status")
        site_day_reasons[day] = reasons

    row_identity: dict[uuid.UUID, uuid.UUID] = {}
    for row in conv_rows:
        identity = _resolve_identity(
            db,
            site_id=site_id,
            pinned=pinned,
            raw_path=row.raw_path,
            url_identity_id=row.url_identity_id,
        )
        row_identity[row.id] = identity.id
        def_currency = site_currency
        for d in pinned.definitions:
            if str(d.get("id")) == str(row.conversion_definition_id):
                def_currency = str(d.get("value_currency") or site_currency)
                break
        ensure_page(identity, def_currency)

    for identity_id, agg in pages.items():
        for day in days:
            day_rows = [
                r
                for r in conv_rows
                if r.date == day and row_identity.get(r.id) == identity_id
            ]
            mismatch = any(
                _is_currency_mismatch(r, value_currency=agg.value_currency)
                for r in day_rows
            )
            if mismatch:
                agg.currency_mismatch = True

            # Start from definition-day status; apply currency mismatch per page only.
            day_status = site_day_def_status[day]
            if mismatch and day_status == STATUS_KNOWN:
                day_status = STATUS_PARTIAL

            agg.day_statuses.append(day_status)
            agg.days_rankable.append(bool(rankable_map.get(day, False)))
            agg.data_completeness["days"][day.isoformat()] = {
                "status": day_status,
                "rankable": bool(rankable_map.get(day, False)),
                "gsc": coverage_map.get((DATASET_GSC_PAGE, day)),
                "ga4": coverage_map.get((DATASET_GA4_LANDING_EVENT, day)),
            }

            day_known = Decimal("0")
            for r in day_rows:
                amount = r.realized_value_component
                if amount is None:
                    continue
                if _is_currency_mismatch(r, value_currency=agg.value_currency):
                    agg.partial_amount += Decimal(amount)
                    _append_reason_code(agg.reasons, "currency_mismatch")
                    continue
                if r.row_result_status == STATUS_KNOWN:
                    day_known += Decimal(amount)
                elif r.row_result_status in {STATUS_PARTIAL, "currency_mismatch"}:
                    agg.partial_amount += Decimal(amount)

            # Diagnostic / realized amount: only sum known contributions on known days.
            if day_status == STATUS_KNOWN:
                agg.known_amount += day_known

            for reason in site_day_reasons[day]:
                _append_reason_code(agg.reasons, reason)

    snapshot_hash = content_fingerprint(
        {
            "manifest_fingerprint": fp,
            "pages": {
                str(i): {
                    "canonical_url": a.canonical_url,
                    "known": str(a.known_amount),
                    "partial": str(a.partial_amount),
                    "statuses": a.day_statuses,
                }
                for i, a in sorted(pages.items(), key=lambda x: str(x[0]))
            },
        }
    )

    snapshot = PageValueSnapshot(
        id=uuid.uuid4(),
        site_id=site_id,
        channel=channel,
        window_days=window_days,
        config_version=pinned.config.version,
        identity_rules_version=pinned.identity.version,
        normalization_algorithm_version=pinned.algorithm_version,
        url_relation_version=pinned.relation.version,
        calculation_version=CALCULATION_VERSION,
        ga4_binding_id=pinned.binding.id,
        ga4_binding_version=pinned.binding.binding_version,
        input_manifest=manifest,
        input_fingerprint=fp,
        snapshot_hash=snapshot_hash,
    )
    db.add(snapshot)
    db.flush()

    for identity_id, agg in pages.items():
        window_status = _rollup_statuses(agg.day_statuses)
        if not any_applicable:
            window_status = STATUS_UNKNOWN
        if agg.currency_mismatch and window_status == STATUS_KNOWN:
            window_status = STATUS_PARTIAL

        if window_status == STATUS_KNOWN:
            amount: Decimal | None = agg.known_amount
        elif window_status in {STATUS_PARTIAL, STATUS_FAILED}:
            # Diagnostic subtotal: known contributions from known days only.
            amount = agg.known_amount
        else:
            amount = None

        days_need_rankable = [
            days[i]
            for i, st in enumerate(agg.day_statuses)
            if st not in {STATUS_INACTIVE, STATUS_UNKNOWN}
        ]
        sources_ok = (
            all(bool(rankable_map.get(d, False)) for d in days_need_rankable)
            if days_need_rankable
            else False
        )
        is_rankable = window_status == STATUS_KNOWN and sources_ok

        db.add(
            PageValueRow(
                id=uuid.uuid4(),
                snapshot_id=snapshot.id,
                url_identity_id=identity_id,
                canonical_url=agg.canonical_url,
                landing_page_realized_value=amount,
                landing_page_realized_value_status=window_status,
                data_completeness=agg.data_completeness,
                is_rankable=is_rankable,
                value_currency=agg.value_currency,
                reasons=normalize_reason_codes(agg.reasons),
            )
        )
    db.flush()
    return snapshot


def cas_clear_site_value_head(
    db: Session,
    *,
    site_id: uuid.UUID,
    channel: str,
    window_days: int,
    expected_input_fingerprint: str,
    snapshot: PageValueSnapshot,
    manifest: dict[str, Any],
) -> bool:
    """Only Value Recompute may clear head: fingerprint must still match claim.

    ``expected_input_fingerprint`` is the fingerprint claimed before compute
    (installed via ``claim_manifest_on_head``). On success, head is marked fresh
    and pointed at ``snapshot`` with the computed manifest fingerprint.
    """
    head = db.scalar(
        select(SiteValueHead)
        .where(
            SiteValueHead.site_id == site_id,
            SiteValueHead.channel == channel,
            SiteValueHead.window_days == window_days,
        )
        .with_for_update()
    )
    if head is None:
        return False
    if head.expected_input_fingerprint != expected_input_fingerprint:
        return False

    new_fp = fingerprint_manifest(manifest)
    head.current_snapshot_id = snapshot.id
    head.is_stale = False
    head.stale_reason = None
    head.expected_input_manifest = dict(manifest)
    head.expected_input_fingerprint = new_fp
    head.expected_definition_revisions = definition_revisions_vector(manifest)
    head.updated_at = datetime.now(timezone.utc)
    db.flush()
    return True


def claim_manifest_on_head(
    db: Session,
    *,
    site_id: uuid.UUID,
    channel: str,
    window_days: int,
    observed_fingerprint: str,
    manifest: dict[str, Any],
) -> str | None:
    """Install computed manifest fingerprint while head remains stale.

    Returns the claimed fingerprint on success, or None if restaled.
    """
    head = db.scalar(
        select(SiteValueHead)
        .where(
            SiteValueHead.site_id == site_id,
            SiteValueHead.channel == channel,
            SiteValueHead.window_days == window_days,
        )
        .with_for_update()
    )
    if head is None:
        return None
    if head.expected_input_fingerprint != observed_fingerprint:
        return None
    new_fp = fingerprint_manifest(manifest)
    head.expected_input_manifest = dict(manifest)
    head.expected_input_fingerprint = new_fp
    head.expected_definition_revisions = definition_revisions_vector(manifest)
    head.is_stale = True
    head.updated_at = datetime.now(timezone.utc)
    db.flush()
    return new_fp


__all__ = [
    "CALCULATION_VERSION",
    "PageValueError",
    "PinnedVersionUnavailable",
    "applicable_definitions_for_day",
    "build_input_manifest",
    "cas_clear_site_value_head",
    "channel_groups_for",
    "claim_manifest_on_head",
    "definition_revisions_vector",
    "fingerprint_manifest",
    "normalize_reason_codes",
    "page_day_status",
    "recompute_page_values",
    "resolve_pinned_inputs",
    "window_dates",
]
