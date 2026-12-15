"""URL normalization and identity upsert (Task 5).

`normalization_algorithm_version` dispatches to a registered historical
implementation — never silently falls through to the latest algorithm.
DB immutability of identity_rule_versions is enforced by triggers (Task 6).
"""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Callable, Mapping
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models import IdentityRuleVersion, Site, SiteConfigVersion, UrlIdentity

Rules = Mapping[str, Any]
NormalizeFn = Callable[[str, Rules], str]


class UnknownAlgorithmVersion(ValueError):
    """Raised when no registered implementation exists for the pinned version."""


def _host_only(value: str | None) -> str:
    """Normalize preferred_host that may accidentally include a scheme/path."""
    if not value:
        return ""
    raw = str(value).strip().lower()
    if "://" in raw:
        return (urlsplit(raw).hostname or "").rstrip(".")
    return raw.split("/")[0].split(":")[0].rstrip(".")


def _normalize_v1(url: str, rules: Rules) -> str:
    parts = urlsplit(url.strip())
    scheme = (parts.scheme or "https").lower()

    preferred = _host_only(rules.get("preferred_host"))
    host = preferred if preferred else (parts.hostname or "")
    host = host.lower()

    port = parts.port
    if port and not (
        (scheme == "https" and port == 443) or (scheme == "http" and port == 80)
    ):
        netloc = f"{host}:{port}"
    else:
        netloc = host

    path = parts.path or "/"
    slash_mode = rules.get("trailing_slash", "strip")
    if slash_mode == "strip" and path != "/" and path.endswith("/"):
        path = path.rstrip("/")
    elif slash_mode == "add" and path != "/" and not path.endswith("/"):
        path = path + "/"

    strip_params = set(rules.get("strip_params") or [])
    query_pairs = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if k not in strip_params
    ]
    # Stable order for identity: preserve first-seen order after strip
    query = urlencode(query_pairs, doseq=True)

    # Fragment never participates in identity
    return urlunsplit((scheme, netloc, path, query, ""))


def _normalize_v2(url: str, rules: Rules) -> str:
    """norm-v1 semantics + path-prefix collapse (norm-v2).

    rules["collapse_paths"]: list of path prefixes (e.g. "/checkouts/").
    A URL whose path equals or falls under a prefix collapses to the prefix
    itself (query dropped), so per-request tokens (Shopify checkout/order
    paths) map to one stable identity. Prefix matching never over-matches:
    "/checkouts" does not match "/checkouts-xyz".
    """
    base = _normalize_v1(url, rules)
    prefixes = rules.get("collapse_paths") or []
    if not prefixes:
        return base
    parts = urlsplit(base)
    path = parts.path or "/"
    for raw_prefix in prefixes:
        prefix = "/" + str(raw_prefix).strip().strip("/")
        if prefix == "/":
            continue
        if path == prefix or path.startswith(prefix + "/"):
            collapsed = prefix.rstrip("/") or "/"
            if rules.get("trailing_slash", "strip") == "add" and collapsed != "/":
                collapsed += "/"
            return urlunsplit((parts.scheme, parts.netloc, collapsed, "", ""))
    return base


ALGORITHM_REGISTRY: dict[str, NormalizeFn] = {
    "norm-v1": _normalize_v1,
    "norm-v2": _normalize_v2,
}

DEFAULT_ALGORITHM_VERSION = "norm-v1"

DEFAULT_STRIP_PARAMS: list[str] = [
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_term",
    "utm_content",
    "gclid",
    "fbclid",
]


def normalize_url(url: str, rules: Rules, algorithm_version: str) -> str:
    """Pure normalize: dispatch by pinned algorithm_version (no silent upgrade)."""
    impl = ALGORITHM_REGISTRY.get(algorithm_version)
    if impl is None:
        raise UnknownAlgorithmVersion(
            f"No normalization implementation for {algorithm_version!r}"
        )
    return impl(url, rules)


def rules_hash(rules: Rules) -> str:
    payload = json.dumps(rules, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def create_or_advance_identity_rules(
    db: Session,
    *,
    site_id: uuid.UUID,
    rules: Rules,
    algorithm_version: str,
) -> IdentityRuleVersion:
    """Insert the next identity_rule_versions row; never UPDATE an existing version.

    Concurrent-safe: locks the site row (FOR UPDATE) before allocating version.
    """
    if algorithm_version not in ALGORITHM_REGISTRY:
        raise UnknownAlgorithmVersion(
            f"No normalization implementation for {algorithm_version!r}"
        )

    site = db.scalar(select(Site).where(Site.id == site_id).with_for_update())
    if site is None:
        raise ValueError(f"Site {site_id} not found")

    current_max = db.scalar(
        select(func.coalesce(func.max(IdentityRuleVersion.version), 0)).where(
            IdentityRuleVersion.site_id == site_id
        )
    )
    next_version = int(current_max or 0) + 1
    row = IdentityRuleVersion(
        id=uuid.uuid4(),
        site_id=site_id,
        version=next_version,
        rules_json=dict(rules),
        normalization_algorithm_version=algorithm_version,
        rules_hash=rules_hash(rules),
    )
    db.add(row)
    db.flush()
    return row


def default_identity_rules(*, preferred_host: str) -> dict[str, Any]:
    """Baseline URL identity rules seeded for new sites."""
    return {
        "preferred_host": _host_only(preferred_host),
        "strip_params": list(DEFAULT_STRIP_PARAMS),
        "trailing_slash": "strip",
    }


def ensure_default_identity_rules(
    db: Session, *, site_id: uuid.UUID
) -> IdentityRuleVersion:
    """Return the latest identity rules, creating v1 defaults if none exist.

    Called from site create and config save so operators are not blocked by a
    missing URL-identity bootstrap step.
    """
    existing = db.scalar(
        select(IdentityRuleVersion)
        .where(IdentityRuleVersion.site_id == site_id)
        .order_by(IdentityRuleVersion.version.desc())
        .limit(1)
    )
    if existing is not None:
        return existing

    site = db.get(Site, site_id)
    if site is None:
        raise ValueError(f"Site {site_id} not found")

    return create_or_advance_identity_rules(
        db,
        site_id=site_id,
        rules=default_identity_rules(preferred_host=site.domain),
        algorithm_version=DEFAULT_ALGORITHM_VERSION,
    )


def upsert_identity(
    db: Session,
    *,
    site_id: uuid.UUID,
    identity_rules_version: int,
    raw_url: str,
    rules: Rules,
    algorithm_version: str,
) -> UrlIdentity:
    """Normalize raw_url and upsert by UK; raw_url is not stored on the identity row."""
    normalized = normalize_url(raw_url, rules, algorithm_version)

    stmt = (
        insert(UrlIdentity)
        .values(
            id=uuid.uuid4(),
            site_id=site_id,
            identity_rules_version=identity_rules_version,
            normalized_url=normalized,
        )
        .on_conflict_do_nothing(
            constraint="uq_url_identities_site_rules_url",
        )
        .returning(UrlIdentity.id)
    )
    inserted_id = db.execute(stmt).scalar_one_or_none()
    db.flush()

    if inserted_id is not None:
        row = db.get(UrlIdentity, inserted_id)
        assert row is not None
        return row

    existing = db.scalar(
        select(UrlIdentity).where(
            UrlIdentity.site_id == site_id,
            UrlIdentity.identity_rules_version == identity_rules_version,
            UrlIdentity.normalized_url == normalized,
        )
    )
    assert existing is not None
    return existing


class IdentityResolver:
    """Per-run identity resolver for source sync.

    Loads the identity rules pinned by the site's latest SiteConfigVersion
    (or an explicit identity_rules_version) once, then resolves each raw url
    via ``upsert_identity`` with an in-memory cache — GSC/GA4 rows carry the
    same URLs across days, so caching keeps a full-window resync at one
    upsert per distinct URL.
    """

    def __init__(
        self,
        db: Session,
        *,
        site_id: uuid.UUID,
        identity_rules_version: int | None = None,
    ):
        self.db = db
        self.site_id = site_id
        if identity_rules_version is None:
            cfg = db.scalar(
                select(SiteConfigVersion)
                .where(SiteConfigVersion.site_id == site_id)
                .order_by(SiteConfigVersion.version.desc())
                .limit(1)
            )
            identity_rules_version = (
                cfg.identity_rules_version if cfg is not None else None
            )
        self.identity_rules_version = identity_rules_version

        rules_row: IdentityRuleVersion | None = None
        if identity_rules_version is not None:
            rules_row = db.scalar(
                select(IdentityRuleVersion).where(
                    IdentityRuleVersion.site_id == site_id,
                    IdentityRuleVersion.version == identity_rules_version,
                )
            )
        self.rules: Rules = dict(rules_row.rules_json or {}) if rules_row else {}
        self.algorithm_version: str | None = (
            rules_row.normalization_algorithm_version if rules_row else None
        )
        self._cache: dict[str, uuid.UUID] = {}

    def resolve(self, raw_url: str) -> uuid.UUID | None:
        """Upsert-and-return the identity id; None when no rules are pinned."""
        if self.identity_rules_version is None or self.algorithm_version is None:
            return None
        cached = self._cache.get(raw_url)
        if cached is not None:
            return cached
        identity = upsert_identity(
            self.db,
            site_id=self.site_id,
            identity_rules_version=self.identity_rules_version,
            raw_url=raw_url,
            rules=self.rules,
            algorithm_version=self.algorithm_version,
        )
        self._cache[raw_url] = identity.id
        return identity.id
