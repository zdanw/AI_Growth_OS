"""One-shot repair: fix bebcare site config + rematerialize event_count → LPV.

Run from apps/api:
  python scripts/repair_bebcare_pipeline.py
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select, text

from app.config import get_settings
from app.db import get_session_factory, reset_db_state
from app.models import (
    Site,
    SiteGoogleBinding,
    SourceDateCoverage,
)
from app.schemas.site import normalize_hostname
from app.services.coverage import DATASET_GA4_LANDING_EVENT, content_fingerprint, record_coverage
from app.services.dedupe_attribution import (
    evaluate_definitions_for_day,
    materialize_event_count_conversions_for_day,
)
from app.services.site_config import (
    load_live_business_profile,
    load_live_conversion_definitions,
    load_live_money_pages,
    save_site_config,
)
from app.services.url_identity import (
    create_or_advance_identity_rules,
    default_identity_rules,
)
from app.services.value_recompute import mark_stale_and_enqueue
from app.workers.tasks_value import lease_value_recompute, process_value_recompute

SITE_ID = uuid.UUID("72de8925-a6ba-43e9-8fc4-bde7e1f21f4a")


def _conversion_defs() -> list[dict]:
    return [
        {
            "id": str(uuid.uuid4()),
            "name": "Purchase",
            "event_name": "purchase",
            "counting_mode": "event_count",
            "value_source": "event_value",
            "fixed_value": None,
            "value_currency": "USD",
            "necessary": True,
        },
        {
            "id": str(uuid.uuid4()),
            "name": "Begin Checkout",
            "event_name": "begin_checkout",
            "counting_mode": "event_count",
            "value_source": "fixed",
            "fixed_value": 5,
            "value_currency": "USD",
            "necessary": False,
        },
        {
            "id": str(uuid.uuid4()),
            "name": "Add to Cart",
            "event_name": "add_to_cart",
            "counting_mode": "event_count",
            "value_source": "fixed",
            "fixed_value": 2,
            "value_currency": "USD",
            "necessary": False,
        },
    ]


def main() -> None:
    get_settings.cache_clear()
    reset_db_state()
    factory = get_session_factory()

    with factory() as db:
        site = db.get(Site, SITE_ID)
        if site is None:
            raise SystemExit(f"site {SITE_ID} not found")

        site.domain = normalize_hostname("bebcare.com")
        site.timezone = "America/New_York"
        site.allowed_hosts = [
            normalize_hostname("bebcare.com"),
            normalize_hostname("www.bebcare.com"),
        ]
        db.flush()

        rules = create_or_advance_identity_rules(
            db,
            site_id=site.id,
            rules=default_identity_rules(preferred_host=site.domain),
            algorithm_version="norm-v1",
        )
        print("identity_rules_version", rules.version, rules.rules_json)

        binding = db.scalar(
            select(SiteGoogleBinding)
            .where(
                SiteGoogleBinding.site_id == site.id,
                SiteGoogleBinding.valid_to.is_(None),
            )
            .order_by(SiteGoogleBinding.binding_version.desc())
            .limit(1)
        )
        if binding is None:
            raise SystemExit("missing GA4 binding")

        # Explicitly pin the new identity rules into a fresh config version.
        cfg = save_site_config(
            db,
            site_id=site.id,
            business_profile=load_live_business_profile(db, site_id=site.id),
            conversion_definitions=_conversion_defs(),
            money_pages=load_live_money_pages(db, site_id=site.id),
            identity_rules_version=rules.version,
            ga4_binding_id=binding.id,
            ga4_binding_version=binding.binding_version,
        )
        print(
            "config_version",
            cfg.version,
            "identity_rules_version",
            cfg.identity_rules_version,
        )

        definitions = load_live_conversion_definitions(db, site_id=site.id)
        coverage_days = db.scalars(
            select(SourceDateCoverage).where(
                SourceDateCoverage.site_id == site.id,
                SourceDateCoverage.source == "ga4",
                SourceDateCoverage.dataset == DATASET_GA4_LANDING_EVENT,
            )
        ).all()

        rematerialized = 0
        for pointer in coverage_days:
            quality = dict(pointer.quality_flags or {})
            quality.pop("timezone_mismatch", None)
            # Keep schema_restriction flag for unique capability, but allow complete.
            status = "complete"
            for bad in ("truncated", "sampling", "data_loss_from_other", "shards_failed"):
                if quality.get(bad):
                    status = "partial"
                    break
            record_coverage(
                db,
                site_id=site.id,
                source="ga4",
                dataset=DATASET_GA4_LANDING_EVENT,
                day=pointer.date,
                status=status,
                sync_batch_id=uuid.uuid4(),
                batch_fingerprint=content_fingerprint(
                    {
                        "repair": "timezone_align_event_count",
                        "day": pointer.date.isoformat(),
                        "prev_generation": int(pointer.coverage_generation),
                        "at": datetime.now(timezone.utc).isoformat(),
                    }
                ),
                quality_flags=quality,
                ga4_binding_id=binding.id,
                ga4_binding_version=binding.binding_version,
                reason=None if status == "complete" else "quality_partial",
            )
            evaluate_definitions_for_day(
                db,
                site_id=site.id,
                day=pointer.date,
                config_version=cfg.version,
                definitions=definitions,
                quality_flags=quality,
                source_status=status,
                unique_five_ready=False,
                timezone_mismatch=False,
            )
            rows = materialize_event_count_conversions_for_day(
                db,
                site_id=site.id,
                day=pointer.date,
                config_version=cfg.version,
                definitions=definitions,
                ga4_binding_id=binding.id,
                quality_flags=quality,
                unique_five_ready=False,
                source_currency=binding.ga4_property_currency,
            )
            rematerialized += len(rows)

        mark_stale_and_enqueue(
            db,
            site_id=site.id,
            channel="organic",
            window_days=28,
            reason_codes=["repair_event_count_pipeline"],
            trigger_refs=[{"repair": "bebcare"}],
            blocking_ga4_outbox_ids=[],
            stale_reason="repair_event_count_pipeline",
        )
        end_date = db.scalar(
            select(func.max(SourceDateCoverage.date)).where(
                SourceDateCoverage.site_id == site.id,
                SourceDateCoverage.source == "ga4",
                SourceDateCoverage.dataset == DATASET_GA4_LANDING_EVENT,
                SourceDateCoverage.status == "complete",
            )
        )
        db.commit()
        print("conversion_rows_written", rematerialized)
        print("recompute_end_date", end_date)

    # Synchronously drain with end_date aligned to synced coverage (avoid
    # site_yesterday shifting the 28d window onto an unsynced edge day).
    owner = f"repair:{uuid.uuid4()}"
    with factory() as db:
        with db.begin():
            leased = lease_value_recompute(db, owner=owner)
            if leased is None:
                raise SystemExit("no value_recompute_queue row to lease")
            queue_id = leased.id
            token = str(leased.lease_token)
            end_date = db.scalar(
                select(func.max(SourceDateCoverage.date)).where(
                    SourceDateCoverage.site_id == SITE_ID,
                    SourceDateCoverage.source == "ga4",
                    SourceDateCoverage.dataset == DATASET_GA4_LANDING_EVENT,
                    SourceDateCoverage.status == "complete",
                )
            )
    with factory() as db:
        with db.begin():
            result = process_value_recompute(
                db,
                queue_id=queue_id,
                lease_token=token,
                owner=owner,
                end_date=end_date,
            )
        print("recompute_result", result)

    with factory() as db:
        rankable = db.execute(
            text(
                "SELECT count(*) FILTER (WHERE is_rankable), count(*) "
                "FROM page_value_rows r JOIN site_value_head h "
                "ON h.current_snapshot_id=r.snapshot_id "
                "WHERE h.site_id=:sid"
            ),
            {"sid": SITE_ID},
        ).one()
        print("rankable_rows", rankable)
        sample = db.execute(
            text(
                "SELECT canonical_url, landing_page_realized_value, is_rankable "
                "FROM page_value_rows r JOIN site_value_head h "
                "ON h.current_snapshot_id=r.snapshot_id "
                "WHERE h.site_id=:sid AND is_rankable "
                "ORDER BY landing_page_realized_value DESC NULLS LAST LIMIT 5"
            ),
            {"sid": SITE_ID},
        ).mappings()
        print("sample_rankable", [dict(r) for r in sample])


if __name__ == "__main__":
    main()
