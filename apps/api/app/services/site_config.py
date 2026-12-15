"""Business / conversion / money-page saves with immutable SiteConfigVersion (Task 7).

Live tables and a new SiteConfigVersion row are written in the same transaction.
Version allocation serializes on the site row (SELECT … FOR UPDATE).
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models import (
    BusinessProfile,
    IdentityRuleVersion,
    MoneyPage,
    Site,
    SiteConfigVersion,
    SiteGoogleBinding,
)

MONEY_PAGE_CATEGORIES = frozenset({"product", "lead", "content", "other"})


class CurrencyMismatchError(ValueError):
    """ConversionDefinition.value_currency must equal Site.currency."""


class SiteConfigError(ValueError):
    """Invalid site config payload or missing prerequisites."""


def snapshot_hash(snapshot: dict[str, Any]) -> str:
    payload = json.dumps(snapshot, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _lock_site(db: Session, site_id: uuid.UUID) -> Site:
    site = db.scalar(select(Site).where(Site.id == site_id).with_for_update())
    if site is None:
        raise SiteConfigError(f"Site {site_id} not found")
    return site


def _validate_conversions(
    definitions: list[dict[str, Any]], *, site_currency: str
) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for raw in definitions:
        d = dict(raw)
        if "id" not in d or not d["id"]:
            d["id"] = str(uuid.uuid4())
        else:
            d["id"] = str(d["id"])
        currency = str(d.get("value_currency") or "").upper()
        if currency != site_currency.upper():
            raise CurrencyMismatchError(
                f"value_currency {currency!r} must equal site currency {site_currency!r}"
            )
        d["value_currency"] = currency
        normalized.append(d)
    return normalized


def _validate_money_pages(pages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for raw in pages:
        p = dict(raw)
        category = p.get("category")
        if category not in MONEY_PAGE_CATEGORIES:
            raise SiteConfigError(f"Invalid money page category: {category!r}")
        if not p.get("raw_url"):
            raise SiteConfigError("money page raw_url is required")
        out.append(
            {
                "raw_url": str(p["raw_url"]),
                "category": category,
                "notes": p.get("notes"),
                "url_identity_id": (
                    str(p["url_identity_id"]) if p.get("url_identity_id") else None
                ),
            }
        )
    return out


def _assert_binding(
    db: Session,
    *,
    site_id: uuid.UUID,
    ga4_binding_id: uuid.UUID,
    ga4_binding_version: int,
) -> SiteGoogleBinding:
    binding = db.scalar(
        select(SiteGoogleBinding).where(
            SiteGoogleBinding.id == ga4_binding_id,
            SiteGoogleBinding.site_id == site_id,
            SiteGoogleBinding.binding_version == ga4_binding_version,
        )
    )
    if binding is None:
        raise SiteConfigError(
            "ga4_binding_id+ga4_binding_version must reference one site_google_bindings row"
        )
    return binding


def _upsert_business_profile(
    db: Session, *, site_id: uuid.UUID, profile: dict[str, Any]
) -> BusinessProfile:
    now = datetime.now(timezone.utc)
    stmt = (
        insert(BusinessProfile)
        .values(
            id=uuid.uuid4(),
            site_id=site_id,
            profile_json=profile,
            updated_at=now,
        )
        .on_conflict_do_update(
            constraint="uq_business_profiles_site_id",
            set_={"profile_json": profile, "updated_at": now},
        )
        .returning(BusinessProfile.id)
    )
    row_id = db.execute(stmt).scalar_one()
    db.flush()
    row = db.get(BusinessProfile, row_id)
    assert row is not None
    return row


def _replace_money_pages(
    db: Session,
    *,
    site_id: uuid.UUID,
    pages: list[dict[str, Any]],
    identity_rules_version: int,
) -> list[MoneyPage]:
    db.execute(delete(MoneyPage).where(MoneyPage.site_id == site_id))
    now = datetime.now(timezone.utc)
    # Server-side identity resolution: UI payloads carry raw_url only, so
    # money pages must be linked to url_identities here — otherwise every
    # money-page-scoped diagnosis rule sees an empty candidate set.
    from app.services.url_identity import upsert_identity

    rules_row = db.scalar(
        select(IdentityRuleVersion).where(
            IdentityRuleVersion.site_id == site_id,
            IdentityRuleVersion.version == identity_rules_version,
        )
    )
    rules = dict(rules_row.rules_json or {}) if rules_row is not None else {}
    algorithm_version = (
        rules_row.normalization_algorithm_version if rules_row is not None else None
    )
    rows: list[MoneyPage] = []
    for p in pages:
        identity_id = (
            uuid.UUID(p["url_identity_id"]) if p.get("url_identity_id") else None
        )
        if identity_id is None:
            identity = upsert_identity(
                db,
                site_id=site_id,
                identity_rules_version=identity_rules_version,
                raw_url=p["raw_url"],
                rules=rules,
                algorithm_version=algorithm_version,
            )
            identity_id = identity.id
        row = MoneyPage(
            id=uuid.uuid4(),
            site_id=site_id,
            raw_url=p["raw_url"],
            url_identity_id=identity_id,
            category=p["category"],
            notes=p.get("notes"),
            created_at=now,
            updated_at=now,
        )
        db.add(row)
        rows.append(row)
    db.flush()
    return rows


def save_site_config(
    db: Session,
    *,
    site_id: uuid.UUID,
    business_profile: dict[str, Any],
    conversion_definitions: list[dict[str, Any]],
    money_pages: list[dict[str, Any]],
    identity_rules_version: int,
    ga4_binding_id: uuid.UUID,
    ga4_binding_version: int,
) -> SiteConfigVersion:
    """Persist live config rows + append an immutable SiteConfigVersion in one txn."""
    site = _lock_site(db, site_id)
    binding = _assert_binding(
        db,
        site_id=site_id,
        ga4_binding_id=ga4_binding_id,
        ga4_binding_version=ga4_binding_version,
    )
    defs = _validate_conversions(conversion_definitions, site_currency=site.currency)
    pages = _validate_money_pages(money_pages)
    profile = dict(business_profile)

    # Explicitly bootstrap relation v1 on first config save (read path never writes).
    from app.services.url_relations import ensure_relation_version

    ensure_relation_version(db, site_id=site_id)

    _upsert_business_profile(db, site_id=site_id, profile=profile)
    _replace_money_pages(
        db,
        site_id=site_id,
        pages=pages,
        identity_rules_version=identity_rules_version,
    )

    snapshot: dict[str, Any] = {
        "business_profile": profile,
        "conversion_definitions": defs,
        "money_pages": pages,
        "identity_rules_version": identity_rules_version,
        "ga4_binding_id": str(binding.id),
        "ga4_binding_version": binding.binding_version,
    }

    current_max = db.scalar(
        select(func.coalesce(func.max(SiteConfigVersion.version), 0)).where(
            SiteConfigVersion.site_id == site_id
        )
    )
    next_version = int(current_max or 0) + 1

    row = SiteConfigVersion(
        id=uuid.uuid4(),
        site_id=site_id,
        version=next_version,
        snapshot_json=snapshot,
        snapshot_hash=snapshot_hash(snapshot),
        identity_rules_version=identity_rules_version,
        ga4_binding_id=binding.id,
        ga4_binding_version=binding.binding_version,
    )
    db.add(row)
    db.flush()
    return row


def load_config_version(
    db: Session, *, site_id: uuid.UUID, version: int
) -> dict[str, Any]:
    """Load a pinned historical snapshot; never falls back to live tables."""
    row = db.scalar(
        select(SiteConfigVersion).where(
            SiteConfigVersion.site_id == site_id,
            SiteConfigVersion.version == version,
        )
    )
    if row is None:
        raise LookupError(
            f"Pinned site_config_version unavailable: site={site_id} version={version}"
        )
    return dict(row.snapshot_json)


def recompute_from_config_version(
    db: Session, *, site_id: uuid.UUID, version: int
) -> dict[str, Any]:
    """Reconstruct config inputs from a specified immutable version (for recompute)."""
    snap = load_config_version(db, site_id=site_id, version=version)
    row = db.scalar(
        select(SiteConfigVersion).where(
            SiteConfigVersion.site_id == site_id,
            SiteConfigVersion.version == version,
        )
    )
    assert row is not None
    return {
        "version": version,
        "business_profile": dict(snap.get("business_profile") or {}),
        "conversion_definitions": list(snap.get("conversion_definitions") or []),
        "money_pages": list(snap.get("money_pages") or []),
        "identity_rules_version": row.identity_rules_version,
        "ga4_binding_id": str(row.ga4_binding_id),
        "ga4_binding_version": row.ga4_binding_version,
        "snapshot_hash": row.snapshot_hash,
    }


def latest_config_version(
    db: Session, *, site_id: uuid.UUID
) -> SiteConfigVersion | None:
    return db.scalar(
        select(SiteConfigVersion)
        .where(SiteConfigVersion.site_id == site_id)
        .order_by(SiteConfigVersion.version.desc())
        .limit(1)
    )


def load_live_business_profile(db: Session, *, site_id: uuid.UUID) -> dict[str, Any]:
    row = db.scalar(select(BusinessProfile).where(BusinessProfile.site_id == site_id))
    if row is None:
        return {}
    return dict(row.profile_json or {})


def load_live_money_pages(db: Session, *, site_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = list(
        db.scalars(
            select(MoneyPage)
            .where(MoneyPage.site_id == site_id)
            .order_by(MoneyPage.raw_url)
        ).all()
    )
    return [
        {
            "raw_url": r.raw_url,
            "category": r.category,
            "notes": r.notes,
            "url_identity_id": str(r.url_identity_id) if r.url_identity_id else None,
        }
        for r in rows
    ]


def load_live_conversion_definitions(
    db: Session, *, site_id: uuid.UUID
) -> list[dict[str, Any]]:
    cfg = latest_config_version(db, site_id=site_id)
    if cfg is None:
        return []
    return list((cfg.snapshot_json or {}).get("conversion_definitions") or [])


def resolve_save_prerequisites(
    db: Session, *, site_id: uuid.UUID
) -> tuple[int, uuid.UUID, int]:
    """Resolve identity_rules_version + current GA4 binding for a config save.

    Prefers the latest SiteConfigVersion pin; otherwise live binding + identity
    rules (auto-seeded when missing). Raises SiteConfigError when Google binding
    is missing.
    """
    from app.services.url_identity import ensure_default_identity_rules

    # Always pin the latest identity rules so advancing URL rules then saving
    # business profile / conversions picks them up (no silent stick on v1).
    rules = ensure_default_identity_rules(db, site_id=site_id)

    cfg = latest_config_version(db, site_id=site_id)
    if cfg is not None:
        return int(rules.version), cfg.ga4_binding_id, cfg.ga4_binding_version

    binding = db.scalar(
        select(SiteGoogleBinding)
        .where(
            SiteGoogleBinding.site_id == site_id,
            SiteGoogleBinding.valid_to.is_(None),
        )
        .order_by(SiteGoogleBinding.binding_version.desc())
        .limit(1)
    )
    if binding is None:
        raise SiteConfigError("Google binding required before saving site config")

    return int(rules.version), binding.id, binding.binding_version


def save_partial_site_config(
    db: Session,
    *,
    site_id: uuid.UUID,
    business_profile: dict[str, Any] | None = None,
    conversion_definitions: list[dict[str, Any]] | None = None,
    money_pages: list[dict[str, Any]] | None = None,
) -> SiteConfigVersion:
    """Save one OpenAPI section while preserving the other live sections."""
    identity_rules_version, ga4_binding_id, ga4_binding_version = (
        resolve_save_prerequisites(db, site_id=site_id)
    )
    return save_site_config(
        db,
        site_id=site_id,
        business_profile=(
            business_profile
            if business_profile is not None
            else load_live_business_profile(db, site_id=site_id)
        ),
        conversion_definitions=(
            conversion_definitions
            if conversion_definitions is not None
            else load_live_conversion_definitions(db, site_id=site_id)
        ),
        money_pages=(
            money_pages
            if money_pages is not None
            else load_live_money_pages(db, site_id=site_id)
        ),
        identity_rules_version=identity_rules_version,
        ga4_binding_id=ga4_binding_id,
        ga4_binding_version=ga4_binding_version,
    )
