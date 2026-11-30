"""Offline metadata checks (no DB required) — fail if models missing/wrong columns."""

from __future__ import annotations


def test_all_dictionary_tables_registered():
    from app.models import Base

    expected = {
        "users",
        "sites",
        "google_credentials",
        "site_google_bindings",
        "oauth_states",
        "identity_rule_versions",
        "url_relation_versions",
        "site_config_versions",
        "business_profiles",
        "money_pages",
        "url_identities",
        "url_relations",
        "url_match_issues",
        "gsc_page_daily",
        "gsc_query_daily",
        "gsc_query_page_daily",
        "ga4_landing_event_daily",
        "ga4_conversion_daily",
        "ga4_landing_event_raw",
        "ga4_dedupe_attribution",
        "ga4_attribution_revision",
        "ga4_recompute_outbox",
        "value_recompute_queue",
        "ga4_definition_date_status",
        "source_date_coverage",
        "source_date_coverage_history",
        "ga4_dedupe_scope_proof",
        "ga4_dedupe_scope_coverage_head",
        "site_value_head",
        "page_value_snapshots",
        "page_value_rows",
        "sync_jobs",
        "crawl_jobs",
        "crawl_urls",
        "audit_events",
    }
    missing = expected - set(Base.metadata.tables)
    assert not missing, f"missing model tables: {sorted(missing)}"


def test_conversion_daily_has_no_binding_column():
    from app.models import Base

    cols = set(Base.metadata.tables["ga4_conversion_daily"].c.keys())
    assert "ga4_binding_id" not in cols


def test_raw_has_dedupe_generated_and_check():
    from app.models import Base

    table = Base.metadata.tables["ga4_landing_event_raw"]
    assert "has_dedupe_key" in table.c
    assert table.c.has_dedupe_key.computed is not None
    check_names = {c.name for c in table.constraints if getattr(c, "name", None)}
    assert "chk_ga4_raw_dedupe_key_consistency" in check_names


def test_binding_unique_constraints():
    from app.models import Base

    table = Base.metadata.tables["site_google_bindings"]
    uk_cols = {
        tuple(sorted(c.columns.keys()))
        for c in table.constraints
        if c.__class__.__name__ == "UniqueConstraint"
    }
    assert ("binding_version", "site_id") in uk_cols
    assert ("binding_version", "id", "site_id") in uk_cols


def test_config_uk_for_raw_composite_fk():
    from app.models import Base

    table = Base.metadata.tables["site_config_versions"]
    uk_cols = {
        tuple(sorted(c.columns.keys()))
        for c in table.constraints
        if c.__class__.__name__ == "UniqueConstraint"
    }
    assert ("ga4_binding_id", "site_id", "version") in uk_cols


def test_raw_partial_unique_indexes():
    from app.models import Base

    table = Base.metadata.tables["ga4_landing_event_raw"]
    names = {ix.name for ix in table.indexes}
    assert "uq_ga4_event_raw_obs_with_key" in names
    assert "uq_ga4_event_raw_obs_no_key" in names


def test_dictionary_synced_to_apps_api_docs():
    from pathlib import Path

    path = Path(__file__).resolve().parents[1] / "docs" / "DATA_DICTIONARY.md"
    assert path.is_file()
    text = path.read_text(encoding="utf-8")
    assert "ga4_landing_event_raw" in text
    assert "site_google_bindings" in text
