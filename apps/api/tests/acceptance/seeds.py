"""Reusable P0 acceptance seed helpers (sites, bindings, LPV, coverage).

Callers supply an already-migrated SQLAlchemy ``Session`` (and optionally
a TestClient for HTTP site creation). Helpers do not create engines.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

DEFAULT_CHANNEL = "organic"
DEFAULT_WINDOW_DAYS = 28
DEFAULT_CURRENCY = "USD"
DEFAULT_TIMEZONE = "UTC"


@dataclass
class AcceptanceSeedResult:
    site_id: uuid.UUID
    domain: str
    binding_id: uuid.UUID
    binding_version: int
    config_version: int
    identity_rules_version: int
    relation_version: int
    snapshot_id: uuid.UUID | None = None
    channel: str = DEFAULT_CHANNEL
    window_days: int = DEFAULT_WINDOW_DAYS
    identities: dict[str, uuid.UUID] = field(default_factory=dict)
    paths: list[str] = field(default_factory=list)


def create_acceptance_site(
    client: TestClient,
    headers: dict[str, str],
    *,
    name: str = "Acceptance Site",
    timezone: str = DEFAULT_TIMEZONE,
    currency: str = DEFAULT_CURRENCY,
) -> uuid.UUID:
    domain = f"accept-{uuid.uuid4().hex[:8]}.example"
    resp = client.post(
        "/api/v1/sites",
        headers=headers,
        json={
            "name": name,
            "domain": domain,
            "timezone": timezone,
            "currency": currency,
            "allowed_hosts": [domain, f"www.{domain}"],
        },
    )
    assert resp.status_code == 201, resp.text
    return uuid.UUID(resp.json()["id"])


def default_page_value_rows() -> list[dict[str, Any]]:
    """P0 board mix: known+rankable, partial (not main-board), unknown."""
    return [
        {
            "path": "/",
            "value": Decimal("100.0000"),
            "status": "known",
            "is_rankable": True,
            "reasons": [],
        },
        {
            "path": "/pricing",
            "value": Decimal("40.0000"),
            "status": "partial",
            "is_rankable": False,
            "reasons": ["currency_mismatch"],
        },
        {
            "path": "/blog",
            "value": None,
            "status": "unknown",
            "is_rankable": False,
            "reasons": [],
        },
    ]


def seed_binding_config_and_identities(
    db: Session,
    *,
    site_id: uuid.UUID,
    paths: list[str] | None = None,
    ga4_property_id: str = "properties/acceptance-111",
    currency: str = DEFAULT_CURRENCY,
    timezone: str = DEFAULT_TIMEZONE,
) -> AcceptanceSeedResult:
    """Seed Google binding, site config, identity rules, relation version, URL identities."""
    from app.models import Site, SiteGoogleBinding
    from app.services.site_config import save_site_config
    from app.services.url_identity import (
        create_or_advance_identity_rules,
        upsert_identity,
    )
    from app.services.url_relations import commit_relation_version

    site = db.get(Site, site_id)
    assert site is not None
    host = site.domain
    path_list = paths or ["/", "/pricing", "/blog"]

    rules = create_or_advance_identity_rules(
        db,
        site_id=site_id,
        rules={
            "preferred_host": host,
            "strip_params": ["utm_source"],
            "trailing_slash": "strip",
        },
        algorithm_version="norm-v1",
    )
    relation = commit_relation_version(db, site_id=site_id)
    binding = SiteGoogleBinding(
        id=uuid.uuid4(),
        site_id=site_id,
        ga4_property_id=ga4_property_id,
        ga4_property_currency=currency,
        ga4_property_timezone=timezone,
        binding_version=1,
    )
    db.add(binding)
    db.flush()

    cfg = save_site_config(
        db,
        site_id=site_id,
        business_profile={"name": "Acceptance"},
        conversion_definitions=[
            {
                "id": str(uuid.uuid4()),
                "name": "lead",
                "event_name": "generate_lead",
                "counting_mode": "event_count",
                "value_source": "fixed",
                "fixed_value": 10,
                "value_currency": currency,
                "necessary": True,
                "effective_from": "2026-01-01",
                "effective_to": None,
            }
        ],
        money_pages=[],
        identity_rules_version=rules.version,
        ga4_binding_id=binding.id,
        ga4_binding_version=binding.binding_version,
    )

    identities: dict[str, uuid.UUID] = {}
    for path in path_list:
        ident = upsert_identity(
            db,
            site_id=site_id,
            identity_rules_version=rules.version,
            raw_url=f"https://{host}{path}",
            rules=rules.rules_json,
            algorithm_version=rules.normalization_algorithm_version,
        )
        identities[path] = ident.id
    db.flush()

    return AcceptanceSeedResult(
        site_id=site_id,
        domain=host,
        binding_id=binding.id,
        binding_version=binding.binding_version,
        config_version=cfg.version,
        identity_rules_version=rules.version,
        relation_version=relation.version,
        identities=identities,
        paths=list(path_list),
    )


def seed_page_value_graph(
    db: Session,
    *,
    site_id: uuid.UUID,
    channel: str = DEFAULT_CHANNEL,
    window_days: int = DEFAULT_WINDOW_DAYS,
    is_stale: bool = False,
    rows: list[dict[str, Any]] | None = None,
    base: AcceptanceSeedResult | None = None,
) -> AcceptanceSeedResult:
    """Seed binding/config/identities (unless ``base`` given) + snapshot/rows/head."""
    from app.models import PageValueRow, PageValueSnapshot, SiteValueHead

    row_specs = rows or default_page_value_rows()
    needed_paths = list(dict.fromkeys(spec["path"] for spec in row_specs))

    if base is None:
        seed = seed_binding_config_and_identities(
            db, site_id=site_id, paths=needed_paths
        )
    else:
        seed = base
        missing = [p for p in needed_paths if p not in seed.identities]
        assert not missing, f"base seed missing identities for paths: {missing}"

    host = seed.domain
    snapshot = PageValueSnapshot(
        id=uuid.uuid4(),
        site_id=site_id,
        channel=channel,
        window_days=window_days,
        config_version=seed.config_version,
        identity_rules_version=seed.identity_rules_version,
        normalization_algorithm_version="norm-v1",
        url_relation_version=seed.relation_version,
        calculation_version="lpv-v1",
        ga4_binding_id=seed.binding_id,
        ga4_binding_version=seed.binding_version,
        input_manifest={"acceptance": True},
        input_fingerprint="acceptance-fp",
        snapshot_hash="acceptance-hash",
    )
    db.add(snapshot)
    db.flush()

    for spec in row_specs:
        path = spec["path"]
        db.add(
            PageValueRow(
                snapshot_id=snapshot.id,
                url_identity_id=seed.identities[path],
                canonical_url=f"https://{host}{path}",
                landing_page_realized_value=spec["value"],
                landing_page_realized_value_status=spec["status"],
                data_completeness={"acceptance": True},
                is_rankable=spec["is_rankable"],
                value_currency=DEFAULT_CURRENCY,
                reasons=spec["reasons"],
            )
        )

    db.add(
        SiteValueHead(
            site_id=site_id,
            channel=channel,
            window_days=window_days,
            current_snapshot_id=snapshot.id,
            is_stale=is_stale,
            stale_reason="acceptance" if is_stale else None,
            expected_definition_revisions={},
            expected_input_manifest={"acceptance": True},
            expected_input_fingerprint="acceptance-fp",
        )
    )
    db.commit()

    seed.snapshot_id = snapshot.id
    seed.channel = channel
    seed.window_days = window_days
    return seed


def seed_coverage_states(
    db: Session,
    *,
    site_id: uuid.UUID,
    statuses: list[str],
    source: str = "gsc",
    dataset: str = "gsc_page",
    start: date | None = None,
    commit: bool = True,
) -> list[date]:
    """Seed contiguous SourceDateCoverage rows starting at ``start`` (default 2026-11-01)."""
    from app.models import SourceDateCoverage

    day0 = start or date(2026, 11, 1)
    dates: list[date] = []
    for i, status in enumerate(statuses):
        d = day0 + timedelta(days=i)
        dates.append(d)
        db.add(
            SourceDateCoverage(
                site_id=site_id,
                source=source,
                dataset=dataset,
                date=d,
                status=status,
                coverage_generation=1,
                content_fingerprint=f"accept-fp-{i}",
                sync_batch_id=uuid.uuid4(),
            )
        )
    if commit:
        db.commit()
    return dates


def seed_p0_acceptance_bundle(
    db: Session,
    *,
    site_id: uuid.UUID,
    coverage_statuses: list[str] | None = None,
) -> AcceptanceSeedResult:
    """One-call P0 bundle: value graph + coverage states for acceptance smoke."""
    seed = seed_page_value_graph(db, site_id=site_id)
    seed_coverage_states(
        db,
        site_id=site_id,
        statuses=coverage_statuses
        or ["complete", "complete", "partial", "complete"],
    )
    return seed
