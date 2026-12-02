"""P0 acceptance smoke: fixtures load; main-board semantics without live Google."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.acceptance.conftest import requires_postgres
from tests.acceptance.seeds import (
    DEFAULT_CHANNEL,
    DEFAULT_WINDOW_DAYS,
    create_acceptance_site,
    seed_p0_acceptance_bundle,
)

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


@requires_postgres
def test_p0_acceptance_fixtures_load(
    acceptance_client: TestClient,
    auth_headers: dict[str, str],
    db_session: Session,
):
    from app.models import SourceDateCoverage

    site_id = create_acceptance_site(acceptance_client, auth_headers)
    seed = seed_p0_acceptance_bundle(db_session, site_id=site_id)

    assert seed.site_id == site_id
    assert seed.snapshot_id is not None
    assert seed.binding_id
    assert set(seed.identities) >= {"/", "/pricing", "/blog"}

    coverage_rows = db_session.scalars(
        select(SourceDateCoverage).where(SourceDateCoverage.site_id == site_id)
    ).all()
    assert len(coverage_rows) == 4
    assert {row.status for row in coverage_rows} == {"complete", "partial"}


@requires_postgres
def test_p0_main_board_only_rankable_known(
    acceptance_client: TestClient,
    auth_headers: dict[str, str],
    db_session: Session,
):
    site_id = create_acceptance_site(acceptance_client, auth_headers)
    seed_p0_acceptance_bundle(db_session, site_id=site_id)

    ranked = acceptance_client.get(
        f"/api/v1/sites/{site_id}/page-values",
        headers=auth_headers,
        params={
            "channel": DEFAULT_CHANNEL,
            "window_days": DEFAULT_WINDOW_DAYS,
            "only_rankable": "true",
        },
    )
    assert ranked.status_code == 200, ranked.text
    ranked_rows = ranked.json()["rows"]
    assert len(ranked_rows) == 1
    only = ranked_rows[0]
    assert set(only.keys()) == FROZEN_PAGE_VALUE_FIELDS
    assert only["landing_page_realized_value_status"] == "known"
    assert only["is_rankable"] is True
    assert only["landing_page_realized_value"] == pytest.approx(100.0)
    assert "value_status" not in only

    all_rows = acceptance_client.get(
        f"/api/v1/sites/{site_id}/page-values",
        headers=auth_headers,
        params={
            "channel": DEFAULT_CHANNEL,
            "window_days": DEFAULT_WINDOW_DAYS,
            "only_rankable": "false",
        },
    )
    assert all_rows.status_code == 200, all_rows.text
    statuses = {
        row["landing_page_realized_value_status"] for row in all_rows.json()["rows"]
    }
    assert statuses == {"known", "partial", "unknown"}


@requires_postgres
def test_p0_console_api_surfaces_for_five_pages(
    acceptance_client: TestClient,
    auth_headers: dict[str, str],
    db_session: Session,
):
    """API surfaces backing the five console pages respond (no live Google)."""
    site_id = create_acceptance_site(acceptance_client, auth_headers)
    seed_p0_acceptance_bundle(db_session, site_id=site_id)

    checks: list[tuple[str, str, int]] = [
        ("GET", f"/api/v1/sites/{site_id}/dashboard", 200),
        ("GET", f"/api/v1/sites/{site_id}/page-values", 200),
        ("GET", f"/api/v1/sites/{site_id}/data-health", 200),
        ("GET", f"/api/v1/sites/{site_id}/business-profile", 200),
        ("GET", f"/api/v1/sites/{site_id}/sync/jobs", 200),
        ("GET", f"/api/v1/sites/{site_id}/crawl/jobs", 200),
    ]
    for method, path, expected in checks:
        resp = acceptance_client.request(
            method,
            path,
            headers=auth_headers,
            params=(
                {
                    "channel": DEFAULT_CHANNEL,
                    "window_days": DEFAULT_WINDOW_DAYS,
                    "only_rankable": "true",
                }
                if path.endswith("/page-values") or path.endswith("/dashboard")
                else None
            ),
        )
        assert resp.status_code == expected, (
            f"{method} {path} -> {resp.status_code} {resp.text}"
        )

    crawl_post = acceptance_client.post(
        f"/api/v1/sites/{site_id}/crawl/jobs",
        headers=auth_headers,
        json={},
    )
    # Crawl trigger is implemented; job stays pending until a worker picks it up.
    assert crawl_post.status_code == 201, crawl_post.text
    assert crawl_post.json()["status"] == "pending"
