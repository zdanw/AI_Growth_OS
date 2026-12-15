"""Task 14: Values API contract tests against frozen OpenAPI."""

from __future__ import annotations

import os
import uuid
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from tests.postgres_support import DATABASE_URL, POSTGRES_SKIP_REASON, postgres_available

ADMIN_EMAIL = "admin@test.local"
ADMIN_PASSWORD = "test-admin-password"
ENCRYPT_KEY = "b" * 64

FROZEN_PAGE_VALUE_FIELDS = {
    "url_identity_id",
    "canonical_url",
    "landing_page_realized_value",
    "landing_page_realized_value_status",
    "data_completeness",
    "is_rankable",
    "value_currency",
    "head_is_stale",
    "reasons",
}

requires_postgres = pytest.mark.skipif(
    not postgres_available(),
    reason=POSTGRES_SKIP_REASON,
)


@pytest.fixture(scope="module")
def values_db_engine():
    from alembic import command
    from alembic.config import Config

    from app.config import get_settings

    os.environ["DATABASE_URL"] = DATABASE_URL
    get_settings.cache_clear()

    eng = create_engine(DATABASE_URL, pool_pre_ping=True)
    with eng.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS citext"))
        conn.execute(text('CREATE EXTENSION IF NOT EXISTS "pgcrypto"'))

    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", DATABASE_URL)
    command.upgrade(cfg, "head")
    yield eng
    eng.dispose()


@pytest.fixture
def values_client(values_db_engine, monkeypatch):
    from app.config import get_settings
    from app.db import reset_db_state
    from app.main import app

    monkeypatch.setenv("DATABASE_URL", DATABASE_URL)
    monkeypatch.setenv("ADMIN_SEED_EMAIL", ADMIN_EMAIL)
    monkeypatch.setenv("ADMIN_SEED_PASSWORD", ADMIN_PASSWORD)
    monkeypatch.setenv("JWT_SECRET_KEY", "test-jwt-secret-key-at-least-32-chars!!")
    monkeypatch.setenv("CREDENTIAL_ENCRYPT_KEY", ENCRYPT_KEY)
    get_settings.cache_clear()
    reset_db_state()

    with TestClient(app) as client:
        yield client

    reset_db_state()
    get_settings.cache_clear()


@pytest.fixture
def auth_headers(values_client: TestClient) -> dict[str, str]:
    login = values_client.post(
        "/api/v1/auth/login",
        json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
    )
    assert login.status_code == 200
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


def _app_db() -> Session:
    from app.db import get_session_factory

    return get_session_factory()()


def _create_site(client: TestClient, headers: dict[str, str]) -> uuid.UUID:
    domain = f"values-{uuid.uuid4().hex[:8]}.example"
    resp = client.post(
        "/api/v1/sites",
        headers=headers,
        json={
            "name": "Values Site",
            "domain": domain,
            "timezone": "UTC",
            "currency": "USD",
            "allowed_hosts": [domain, f"www.{domain}"],
        },
    )
    assert resp.status_code == 201, resp.text
    return uuid.UUID(resp.json()["id"])


def _seed_value_graph(
    db: Session,
    *,
    site_id: uuid.UUID,
    channel: str = "organic",
    window_days: int = 28,
    is_stale: bool = False,
    rows: list[dict] | None = None,
) -> None:
    from app.models import PageValueRow, PageValueSnapshot, Site, SiteGoogleBinding, SiteValueHead
    from app.services.site_config import save_site_config
    from app.services.url_identity import (
        create_or_advance_identity_rules,
        upsert_identity,
    )
    from app.services.url_relations import commit_relation_version

    site = db.get(Site, site_id)
    assert site is not None
    host = site.domain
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
        ga4_property_id="properties/111",
        ga4_property_currency="USD",
        ga4_property_timezone="UTC",
        binding_version=1,
    )
    db.add(binding)
    db.flush()
    cfg = save_site_config(
        db,
        site_id=site_id,
        business_profile={"name": "Values"},
        conversion_definitions=[
            {
                "id": str(uuid.uuid4()),
                "name": "lead",
                "event_name": "generate_lead",
                "counting_mode": "event_count",
                "value_source": "fixed",
                "fixed_value": 10,
                "value_currency": "USD",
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

    identities = {}
    for path in ("/", "/pricing", "/blog"):
        identities[path] = upsert_identity(
            db,
            site_id=site_id,
            identity_rules_version=rules.version,
            raw_url=f"https://{host}{path}",
            rules=rules.rules_json,
            algorithm_version=rules.normalization_algorithm_version,
        )
    db.flush()

    snapshot = PageValueSnapshot(
        id=uuid.uuid4(),
        site_id=site_id,
        channel=channel,
        window_days=window_days,
        config_version=cfg.version,
        identity_rules_version=rules.version,
        normalization_algorithm_version="norm-v1",
        url_relation_version=relation.version,
        calculation_version="lpv-v1",
        ga4_binding_id=binding.id,
        ga4_binding_version=binding.binding_version,
        input_manifest={"seed": True},
        input_fingerprint="seed-fp",
        snapshot_hash="seed-hash",
    )
    db.add(snapshot)
    db.flush()

    default_rows = rows or [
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
    for spec in default_rows:
        ident = identities[spec["path"]]
        db.add(
            PageValueRow(
                snapshot_id=snapshot.id,
                url_identity_id=ident.id,
                canonical_url=f"https://{host}{spec['path']}",
                landing_page_realized_value=spec["value"],
                landing_page_realized_value_status=spec["status"],
                data_completeness={"seed": True},
                is_rankable=spec["is_rankable"],
                value_currency="USD",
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
            stale_reason="test" if is_stale else None,
            expected_definition_revisions={},
            expected_input_manifest={"seed": True},
            expected_input_fingerprint="seed-fp",
        )
    )
    db.commit()


def _seed_coverage(
    db: Session,
    *,
    site_id: uuid.UUID,
    statuses: list[str],
) -> None:
    from datetime import date, timedelta

    from app.models import SourceDateCoverage

    day0 = date(2026, 11, 1)
    for i, status in enumerate(statuses):
        db.add(
            SourceDateCoverage(
                site_id=site_id,
                source="gsc",
                dataset="gsc_page",
                date=day0 + timedelta(days=i),
                status=status,
                coverage_generation=1,
                content_fingerprint=f"fp-{i}",
                sync_batch_id=uuid.uuid4(),
            )
        )
    db.commit()


@requires_postgres
def test_values_routes_require_auth(values_client: TestClient):
    site_id = uuid.uuid4()
    for path in (
        f"/api/v1/sites/{site_id}/page-values",
        f"/api/v1/sites/{site_id}/dashboard",
        f"/api/v1/sites/{site_id}/data-health",
        f"/api/v1/sites/{site_id}/search-overview",
    ):
        response = values_client.get(path)
        assert response.status_code == 401
        assert response.json()["error"]["code"] == "unauthorized"


@requires_postgres
def test_page_values_frozen_fields_and_no_value_status(
    values_client: TestClient,
    auth_headers: dict[str, str],
):
    site_id = _create_site(values_client, auth_headers)
    db = _app_db()
    try:
        _seed_value_graph(db, site_id=site_id, is_stale=False)
    finally:
        db.close()

    response = values_client.get(
        f"/api/v1/sites/{site_id}/page-values",
        headers=auth_headers,
        params={"channel": "organic", "window_days": 28, "only_rankable": "false"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert "schema_version" in body
    assert body["schema_version"]
    assert "next_cursor" in body
    assert "rows" in body
    assert len(body["rows"]) >= 1

    for row in body["rows"]:
        assert set(row.keys()) == FROZEN_PAGE_VALUE_FIELDS
        assert "value_status" not in row
        assert isinstance(row["is_rankable"], bool)
        assert isinstance(row["head_is_stale"], bool)
        assert row["landing_page_realized_value_status"] in {
            "known",
            "partial",
            "unknown",
            "failed",
        }
        assert isinstance(row["reasons"], list)
        assert isinstance(row["data_completeness"], dict)
        assert len(row["value_currency"]) == 3
        value = row["landing_page_realized_value"]
        assert value is None or isinstance(value, (int, float))
        assert not isinstance(value, str)


@requires_postgres
def test_page_values_only_rankable_filter(
    values_client: TestClient,
    auth_headers: dict[str, str],
):
    site_id = _create_site(values_client, auth_headers)
    db = _app_db()
    try:
        _seed_value_graph(db, site_id=site_id, is_stale=False)
    finally:
        db.close()

    default = values_client.get(
        f"/api/v1/sites/{site_id}/page-values",
        headers=auth_headers,
        params={"channel": "organic", "window_days": 28},
    )
    assert default.status_code == 200, default.text
    default_rows = default.json()["rows"]
    assert len(default_rows) == 1
    assert default_rows[0]["is_rankable"] is True
    assert default_rows[0]["landing_page_realized_value_status"] == "known"
    assert default_rows[0]["head_is_stale"] is False

    all_rows = values_client.get(
        f"/api/v1/sites/{site_id}/page-values",
        headers=auth_headers,
        params={"channel": "organic", "window_days": 28, "only_rankable": "false"},
    )
    assert all_rows.status_code == 200
    assert len(all_rows.json()["rows"]) == 3


@requires_postgres
def test_page_values_only_rankable_excludes_stale_head(
    values_client: TestClient,
    auth_headers: dict[str, str],
):
    site_id = _create_site(values_client, auth_headers)
    db = _app_db()
    try:
        _seed_value_graph(db, site_id=site_id, is_stale=True)
    finally:
        db.close()

    filtered = values_client.get(
        f"/api/v1/sites/{site_id}/page-values",
        headers=auth_headers,
        params={"channel": "organic", "window_days": 28, "only_rankable": "true"},
    )
    assert filtered.status_code == 200
    assert filtered.json()["rows"] == []

    unfiltered = values_client.get(
        f"/api/v1/sites/{site_id}/page-values",
        headers=auth_headers,
        params={"channel": "organic", "window_days": 28, "only_rankable": "false"},
    )
    assert unfiltered.status_code == 200
    rows = unfiltered.json()["rows"]
    assert len(rows) == 3
    assert all(row["head_is_stale"] is True for row in rows)


@requires_postgres
def test_page_values_pagination_cursor(
    values_client: TestClient,
    auth_headers: dict[str, str],
):
    site_id = _create_site(values_client, auth_headers)
    db = _app_db()
    try:
        _seed_value_graph(db, site_id=site_id, is_stale=False)
    finally:
        db.close()

    first = values_client.get(
        f"/api/v1/sites/{site_id}/page-values",
        headers=auth_headers,
        params={
            "channel": "organic",
            "window_days": 28,
            "only_rankable": "false",
            "limit": 2,
        },
    )
    assert first.status_code == 200
    body = first.json()
    assert len(body["rows"]) == 2
    assert body["next_cursor"] is not None

    second = values_client.get(
        f"/api/v1/sites/{site_id}/page-values",
        headers=auth_headers,
        params={
            "channel": "organic",
            "window_days": 28,
            "only_rankable": "false",
            "limit": 2,
            "cursor": body["next_cursor"],
        },
    )
    assert second.status_code == 200
    assert len(second.json()["rows"]) == 1
    assert second.json()["next_cursor"] is None


@requires_postgres
def test_dashboard_main_rank_summary(
    values_client: TestClient,
    auth_headers: dict[str, str],
):
    site_id = _create_site(values_client, auth_headers)
    db = _app_db()
    try:
        _seed_value_graph(db, site_id=site_id, is_stale=False)
    finally:
        db.close()

    response = values_client.get(
        f"/api/v1/sites/{site_id}/dashboard",
        headers=auth_headers,
        params={"channel": "organic", "window_days": 28},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert "schema_version" in body
    assert body["head_is_stale"] is False
    assert body["rankable_page_count"] == 1
    total = body["total_landing_page_realized_value"]
    assert isinstance(total, (int, float))
    assert not isinstance(total, str)
    assert total == 100.0
    assert body["value_currency"] == "USD"
    assert "value_status" not in body


@requires_postgres
def test_page_values_and_dashboard_amounts_are_json_numbers(
    values_client: TestClient,
    auth_headers: dict[str, str],
):
    """Frozen OpenAPI number|null must serialize as JSON number, not Decimal string."""
    site_id = _create_site(values_client, auth_headers)
    db = _app_db()
    try:
        _seed_value_graph(db, site_id=site_id, is_stale=False)
    finally:
        db.close()

    page_values = values_client.get(
        f"/api/v1/sites/{site_id}/page-values",
        headers=auth_headers,
        params={"channel": "organic", "window_days": 28, "only_rankable": "true"},
    )
    assert page_values.status_code == 200
    # Wire must be JSON number, not a quoted Decimal string.
    assert '"landing_page_realized_value":"' not in page_values.text.replace(" ", "")
    row = page_values.json()["rows"][0]
    assert isinstance(row["landing_page_realized_value"], (int, float))
    assert row["landing_page_realized_value"] == 100.0

    dashboard = values_client.get(
        f"/api/v1/sites/{site_id}/dashboard",
        headers=auth_headers,
        params={"channel": "organic", "window_days": 28},
    )
    assert dashboard.status_code == 200
    assert '"total_landing_page_realized_value":"' not in dashboard.text.replace(
        " ", ""
    )
    total = dashboard.json()["total_landing_page_realized_value"]
    assert isinstance(total, (int, float))
    assert total == 100.0


@requires_postgres
def test_page_values_validation_errors(
    values_client: TestClient,
    auth_headers: dict[str, str],
):
    site_id = _create_site(values_client, auth_headers)
    over = values_client.get(
        f"/api/v1/sites/{site_id}/page-values",
        headers=auth_headers,
        params={"limit": 201},
    )
    assert over.status_code == 422
    assert over.json()["error"]["code"] == "validation_error"

    bad_cursor = values_client.get(
        f"/api/v1/sites/{site_id}/page-values",
        headers=auth_headers,
        params={"cursor": "not-a-uuid"},
    )
    assert bad_cursor.status_code == 422
    assert bad_cursor.json()["error"]["code"] == "validation_error"


@requires_postgres
def test_dashboard_missing_head_returns_zeros(
    values_client: TestClient,
    auth_headers: dict[str, str],
):
    site_id = _create_site(values_client, auth_headers)
    response = values_client.get(
        f"/api/v1/sites/{site_id}/dashboard",
        headers=auth_headers,
        params={"channel": "organic", "window_days": 28},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["head_is_stale"] is False
    assert body["rankable_page_count"] == 0
    assert body["total_landing_page_realized_value"] is None
    assert body["value_currency"] is None


@requires_postgres
def test_dashboard_head_stale_error(
    values_client: TestClient,
    auth_headers: dict[str, str],
):
    site_id = _create_site(values_client, auth_headers)
    db = _app_db()
    try:
        _seed_value_graph(db, site_id=site_id, is_stale=True)
    finally:
        db.close()

    response = values_client.get(
        f"/api/v1/sites/{site_id}/dashboard",
        headers=auth_headers,
        params={"channel": "organic", "window_days": 28},
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "head_stale"


@requires_postgres
def test_data_health_coverage_partial_failed_summary(
    values_client: TestClient,
    auth_headers: dict[str, str],
):
    site_id = _create_site(values_client, auth_headers)
    db = _app_db()
    try:
        _seed_coverage(
            db,
            site_id=site_id,
            statuses=["complete", "complete", "partial", "failed", "delayed"],
        )
    finally:
        db.close()

    response = values_client.get(
        f"/api/v1/sites/{site_id}/data-health",
        headers=auth_headers,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert "schema_version" in body
    assert body["coverage"] == 2
    assert body["partial"] == 1
    assert body["failed"] == 1
    assert "value_status" not in body


@requires_postgres
def test_page_values_reasons_string_codes_from_engine_recompute(
    values_client: TestClient,
    auth_headers: dict[str, str],
):
    """Engine snapshot reasons must surface as OpenAPI string codes via /page-values."""
    from datetime import date, datetime, timezone
    from decimal import Decimal

    from app.models import (
        Ga4ConversionDaily,
        Ga4DefinitionDateStatus,
        Site,
        SiteGoogleBinding,
        SiteValueHead,
        SourceDateCoverage,
    )
    from app.services.page_value import recompute_page_values
    from app.services.site_config import save_site_config
    from app.services.url_identity import (
        create_or_advance_identity_rules,
        upsert_identity,
    )
    from app.services.url_relations import commit_relation_version

    site_id = _create_site(values_client, auth_headers)
    day = date(2026, 11, 20)
    db = _app_db()
    try:
        site = db.get(Site, site_id)
        assert site is not None
        host = site.domain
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
        commit_relation_version(db, site_id=site_id)
        binding = SiteGoogleBinding(
            id=uuid.uuid4(),
            site_id=site_id,
            ga4_property_id="properties/222",
            ga4_property_currency="USD",
            ga4_property_timezone="UTC",
            binding_version=1,
        )
        db.add(binding)
        db.flush()
        event_def_id = uuid.uuid4()
        unique_def_id = uuid.uuid4()
        cfg = save_site_config(
            db,
            site_id=site_id,
            business_profile={"name": "Reasons"},
            conversion_definitions=[
                {
                    "id": str(event_def_id),
                    "name": "lead",
                    "event_name": "generate_lead",
                    "counting_mode": "event_count",
                    "value_source": "fixed",
                    "fixed_value": 10,
                    "value_currency": "USD",
                    "necessary": True,
                    "effective_from": "2026-01-01",
                    "effective_to": None,
                },
                {
                    "id": str(unique_def_id),
                    "name": "purchase",
                    "event_name": "purchase",
                    "counting_mode": "unique_conversion_id",
                    "value_source": "event_param",
                    "value_event_param": "value",
                    "value_currency": "USD",
                    "necessary": False,
                    "effective_from": "2026-01-01",
                    "effective_to": None,
                },
            ],
            money_pages=[],
            identity_rules_version=rules.version,
            ga4_binding_id=binding.id,
            ga4_binding_version=binding.binding_version,
        )
        identity = upsert_identity(
            db,
            site_id=site_id,
            identity_rules_version=rules.version,
            raw_url=f"https://{host}/",
            rules=rules.rules_json,
            algorithm_version=rules.normalization_algorithm_version,
        )
        for source, dataset in (
            ("gsc", "gsc_page"),
            ("ga4", "ga4_landing_event"),
        ):
            db.add(
                SourceDateCoverage(
                    site_id=site_id,
                    source=source,
                    dataset=dataset,
                    date=day,
                    status="complete",
                    coverage_generation=1,
                    content_fingerprint=f"{source}-fp",
                    sync_batch_id=uuid.uuid4(),
                    ga4_binding_id=binding.id if source == "ga4" else None,
                    ga4_binding_version=binding.binding_version
                    if source == "ga4"
                    else None,
                )
            )
        for def_id, mode in (
            (event_def_id, "event_count"),
            (unique_def_id, "unique_conversion_id"),
        ):
            db.add(
                Ga4DefinitionDateStatus(
                    id=uuid.uuid4(),
                    site_id=site_id,
                    date=day,
                    conversion_definition_id=def_id,
                    config_version=cfg.version,
                    requested_counting_mode=mode,
                    status="complete",
                    aggregate_count_capability="ready",
                    event_level_unique_capability="ready",
                    evaluated_at=datetime.now(timezone.utc),
                    reason=None,
                )
            )
        db.add(
            Ga4ConversionDaily(
                id=uuid.uuid4(),
                site_id=site_id,
                date=day,
                raw_path="/",
                channel_group="Organic Search",
                event_name="generate_lead",
                url_identity_id=identity.id,
                conversion_definition_id=event_def_id,
                config_version=cfg.version,
                event_count=1,
                realized_value_component=Decimal("40"),
                source_currency="EUR",
                unique_dedupe_claimed=False,
                aggregation_only=True,
                row_result_status="currency_mismatch",
                aggregate_count_capability="ready",
                event_level_unique_capability="ready",
                reasons=[{"code": "currency_mismatch"}],
                attribution_revision=0,
            )
        )
        db.flush()
        snap = recompute_page_values(
            db,
            site_id=site_id,
            channel="organic",
            window_days=1,
            end_date=day,
        )
        db.add(
            SiteValueHead(
                site_id=site_id,
                channel="organic",
                window_days=1,
                current_snapshot_id=snap.id,
                is_stale=False,
                stale_reason=None,
                expected_definition_revisions={},
                expected_input_manifest=snap.input_manifest,
                expected_input_fingerprint=snap.input_fingerprint,
            )
        )
        db.commit()
    finally:
        db.close()

    response = values_client.get(
        f"/api/v1/sites/{site_id}/page-values",
        headers=auth_headers,
        params={"channel": "organic", "window_days": 1, "only_rankable": "false"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["rows"], body
    mismatch_rows = [
        r for r in body["rows"] if "currency_mismatch" in (r.get("reasons") or [])
    ]
    assert mismatch_rows, body["rows"]
    for row in body["rows"]:
        assert isinstance(row["reasons"], list)
        assert all(isinstance(code, str) for code in row["reasons"])
        assert all(not code.startswith("{") for code in row["reasons"])


@requires_postgres
def test_page_values_normalizes_legacy_dict_reasons(
    values_client: TestClient,
    auth_headers: dict[str, str],
):
    site_id = _create_site(values_client, auth_headers)
    db = _app_db()
    try:
        _seed_value_graph(
            db,
            site_id=site_id,
            is_stale=False,
            window_days=28,
            rows=[
                {
                    "path": "/",
                    "value": Decimal("10.0000"),
                    "status": "partial",
                    "is_rankable": False,
                    "reasons": [{"code": "currency_mismatch", "date": "2026-11-20"}],
                }
            ],
        )
    finally:
        db.close()

    response = values_client.get(
        f"/api/v1/sites/{site_id}/page-values",
        headers=auth_headers,
        params={"channel": "organic", "window_days": 28, "only_rankable": "false"},
    )
    assert response.status_code == 200, response.text
    rows = response.json()["rows"]
    assert len(rows) == 1
    assert rows[0]["reasons"] == ["currency_mismatch"]


@requires_postgres
def test_values_site_not_found(
    values_client: TestClient, auth_headers: dict[str, str]
):
    missing = uuid.uuid4()
    for path in (
        f"/api/v1/sites/{missing}/page-values",
        f"/api/v1/sites/{missing}/dashboard",
        f"/api/v1/sites/{missing}/data-health",
        f"/api/v1/sites/{missing}/search-overview",
    ):
        response = values_client.get(path, headers=auth_headers)
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "not_found"


@requires_postgres
def test_search_overview_aggregates_gsc_daily(
    values_client: TestClient,
    auth_headers: dict[str, str],
):
    from datetime import date, timedelta

    from app.models import GscPageDaily, GscQueryDaily

    site_id = _create_site(values_client, auth_headers)
    today = date.today()
    day_a = today - timedelta(days=1)
    day_b = today - timedelta(days=2)
    sync_batch = uuid.uuid4()
    db = _app_db()
    try:
        db.add_all(
            [
                GscPageDaily(
                    id=uuid.uuid4(),
                    site_id=site_id,
                    date=day_a,
                    raw_url=f"https://example.com/page-1",
                    clicks=30,
                    impressions=1000,
                    ctr=Decimal("0.03"),
                    position=Decimal("5.0"),
                    timezone_at_write="UTC",
                    sync_batch_id=sync_batch,
                ),
                GscPageDaily(
                    id=uuid.uuid4(),
                    site_id=site_id,
                    date=day_a,
                    raw_url=f"https://example.com/page-2",
                    clicks=10,
                    impressions=500,
                    ctr=Decimal("0.02"),
                    position=Decimal("8.0"),
                    timezone_at_write="UTC",
                    sync_batch_id=sync_batch,
                ),
                GscPageDaily(
                    id=uuid.uuid4(),
                    site_id=site_id,
                    date=day_b,
                    raw_url=f"https://example.com/page-1",
                    clicks=20,
                    impressions=800,
                    ctr=Decimal("0.025"),
                    position=Decimal("6.0"),
                    timezone_at_write="UTC",
                    sync_batch_id=sync_batch,
                ),
                GscQueryDaily(
                    id=uuid.uuid4(),
                    site_id=site_id,
                    date=day_a,
                    query="baby monitor",
                    clicks=25,
                    impressions=900,
                    ctr=Decimal("0.028"),
                    position=Decimal("4.0"),
                    timezone_at_write="UTC",
                    sync_batch_id=sync_batch,
                ),
                GscQueryDaily(
                    id=uuid.uuid4(),
                    site_id=site_id,
                    date=day_b,
                    query="baby monitor",
                    clicks=15,
                    impressions=700,
                    ctr=Decimal("0.021"),
                    position=Decimal("5.0"),
                    timezone_at_write="UTC",
                    sync_batch_id=sync_batch,
                ),
            ]
        )
        db.commit()
    finally:
        db.close()

    response = values_client.get(
        f"/api/v1/sites/{site_id}/search-overview",
        headers=auth_headers,
        params={"window_days": 28},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["schema_version"]
    assert body["window_days"] == 28
    assert len(body["series"]) == 28
    by_date = {p["date"]: p for p in body["series"]}
    assert by_date[day_a.isoformat()] == {
        "date": day_a.isoformat(),
        "clicks": 40,
        "impressions": 1500,
    }
    assert by_date[day_b.isoformat()]["clicks"] == 20
    # Days without data are zero-filled, not missing.
    assert by_date[(day_b - timedelta(days=1)).isoformat()] == {
        "date": (day_b - timedelta(days=1)).isoformat(),
        "clicks": 0,
        "impressions": 0,
    }
    assert body["totals"]["clicks"] == 60
    assert body["totals"]["impressions"] == 2300
    assert body["totals"]["ctr"] == 60 / 2300
    assert body["totals"]["avg_position"] is not None
    assert len(body["top_pages"]) == 2
    assert body["top_pages"][0]["url"] == "https://example.com/page-1"
    assert body["top_pages"][0]["clicks"] == 50
    assert len(body["top_queries"]) == 1
    assert body["top_queries"][0]["query"] == "baby monitor"
    assert body["top_queries"][0]["clicks"] == 40


@requires_postgres
def test_search_overview_empty_site_returns_zero_filled_series(
    values_client: TestClient,
    auth_headers: dict[str, str],
):
    site_id = _create_site(values_client, auth_headers)
    response = values_client.get(
        f"/api/v1/sites/{site_id}/search-overview",
        headers=auth_headers,
        params={"window_days": 7},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(body["series"]) == 7
    assert all(p["clicks"] == 0 and p["impressions"] == 0 for p in body["series"])
    assert body["totals"]["clicks"] == 0
    assert body["totals"]["impressions"] == 0
    assert body["totals"]["ctr"] is None
    assert body["totals"]["avg_position"] is None
    assert body["top_pages"] == []
    assert body["top_queries"] == []
