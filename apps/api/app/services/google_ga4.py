"""Google Analytics 4 source sync + definition evaluation hook (Task 11)."""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

import httpx
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings
from app.models import (
    GoogleCredential,
    Ga4LandingEventDaily,
    Site,
    SiteConfigVersion,
    SiteGoogleBinding,
)
from app.security.token_crypto import decrypt_secret, encrypt_secret
from app.services.coverage import (
    DATASET_GA4_LANDING_EVENT,
    content_fingerprint,
    record_coverage,
)
from app.services.dedupe_attribution import (
    evaluate_definitions_for_day,
    invalidate_scope_head,
    materialize_event_count_conversions_for_day,
    reconcile_unique_scope_proofs,
)
from app.services.site_config import save_site_config
from app.services.url_identity import IdentityResolver
from app.services.value_recompute import mark_stale_and_enqueue

TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
ADMIN_PROPERTY_URL = "https://analyticsadmin.googleapis.com/v1beta/{property}"
DATA_RUN_REPORT_URL = (
    "https://analyticsdata.googleapis.com/v1beta/{property}:runReport"
)
DEFAULT_PAGE_SIZE = 100000
DEFAULT_BACKOFF_BASE = 1.0
DEFAULT_MAX_ATTEMPTS = 5


class Ga4SyncError(ValueError):
    """GA4 sync failed."""


class Ga4HttpError(Ga4SyncError):
    def __init__(self, message: str, *, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True)
class Ga4SyncPrep:
    site_id: uuid.UUID
    site_timezone: str
    site_currency: str
    binding_id: uuid.UUID
    binding_version: int
    property_id: str
    property_timezone: str
    property_currency: str
    config_version: int
    conversion_definitions: list[dict[str, Any]]
    identity_rules_version: int
    access_token: str
    encrypt_key: str
    credential_id: uuid.UUID
    timezone_mismatch: bool


@dataclass
class FetchedGa4Day:
    day: date
    rows: list[dict[str, Any]]
    status: str
    quality_flags: dict[str, Any] = field(default_factory=dict)
    unique_five_ready: bool = False
    property_metadata: dict[str, Any] | None = None


def ga4_request_with_backoff(
    client: httpx.Client,
    method: str,
    url: str,
    *,
    sleep: Callable[[float], None],
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    backoff_base: float = DEFAULT_BACKOFF_BASE,
    **kwargs: Any,
) -> httpx.Response:
    delay = backoff_base
    last: httpx.Response | None = None
    for attempt in range(max_attempts):
        response = client.request(method, url, **kwargs)
        last = response
        if response.status_code != 429 and response.status_code < 500:
            return response
        if attempt + 1 >= max_attempts:
            break
        retry_after = response.headers.get("Retry-After")
        if retry_after is not None:
            try:
                sleep(float(retry_after))
            except ValueError:
                sleep(delay)
                delay *= 2
        else:
            sleep(delay)
            delay *= 2
    status = last.status_code if last is not None else None
    raise Ga4HttpError(
        f"GA4 request failed after {max_attempts} attempts (last status={status})",
        status_code=status,
    )


def _daterange(start: date, end: date) -> Iterable[date]:
    cur = start
    while cur <= end:
        yield cur
        cur = cur + timedelta(days=1)


def _current_binding(db: Session, site_id: uuid.UUID) -> SiteGoogleBinding:
    binding = db.scalar(
        select(SiteGoogleBinding)
        .where(
            SiteGoogleBinding.site_id == site_id,
            SiteGoogleBinding.valid_to.is_(None),
        )
        .order_by(SiteGoogleBinding.binding_version.desc())
        .limit(1)
    )
    if binding is None or not binding.ga4_property_id:
        raise Ga4SyncError("Site has no active GA4 binding (ga4_property_id)")
    return binding


def _latest_config(db: Session, site_id: uuid.UUID) -> SiteConfigVersion:
    row = db.scalar(
        select(SiteConfigVersion)
        .where(SiteConfigVersion.site_id == site_id)
        .order_by(SiteConfigVersion.version.desc())
        .limit(1)
    )
    if row is None:
        raise Ga4SyncError("Site has no SiteConfigVersion; save config before GA4 sync")
    return row


def _load_credential(db: Session, site_id: uuid.UUID) -> GoogleCredential:
    cred = db.scalar(select(GoogleCredential).where(GoogleCredential.site_id == site_id))
    if cred is None or not cred.encrypted_refresh_token:
        raise Ga4SyncError("Site has no Google refresh token")
    return cred


def _access_token(
    db: Session,
    cred: GoogleCredential,
    *,
    client: httpx.Client,
    sleep: Callable[[float], None],
    encrypt_key: str,
) -> str:
    now = datetime.now(timezone.utc)
    expiry = cred.token_expiry
    if expiry is not None and expiry.tzinfo is None:
        expiry = expiry.replace(tzinfo=timezone.utc)

    if cred.encrypted_access_token and expiry is not None and expiry > now + timedelta(seconds=60):
        return decrypt_secret(cred.encrypted_access_token, encrypt_key)

    settings = get_settings()
    if not settings.google_client_id or not settings.google_client_secret:
        raise Ga4SyncError(
            "GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET are required to refresh access token"
        )

    refresh = decrypt_secret(cred.encrypted_refresh_token, encrypt_key)  # type: ignore[arg-type]
    response = ga4_request_with_backoff(
        client,
        "POST",
        TOKEN_ENDPOINT,
        sleep=sleep,
        data={
            "client_id": settings.google_client_id,
            "client_secret": settings.google_client_secret,
            "refresh_token": refresh,
            "grant_type": "refresh_token",
        },
    )
    if response.status_code >= 400:
        raise Ga4HttpError(
            f"Token refresh failed: HTTP {response.status_code}",
            status_code=response.status_code,
        )
    payload = response.json()
    access = payload.get("access_token")
    if not access:
        raise Ga4SyncError("Token refresh response missing access_token")
    cred.encrypted_access_token = encrypt_secret(access, encrypt_key)
    expires_in = payload.get("expires_in")
    if expires_in is not None:
        cred.token_expiry = now + timedelta(seconds=int(expires_in))
    cred.updated_at = now
    db.flush()
    return access


def fetch_property_metadata(
    *,
    client: httpx.Client,
    sleep: Callable[[float], None],
    access_token: str,
    property_id: str,
) -> dict[str, Any]:
    """Fetch Admin API property; returns id/timeZone/currencyCode."""
    prop = property_id if property_id.startswith("properties/") else f"properties/{property_id}"
    response = ga4_request_with_backoff(
        client,
        "GET",
        ADMIN_PROPERTY_URL.format(property=prop),
        sleep=sleep,
        headers={"Authorization": f"Bearer {access_token}"},
    )
    if response.status_code >= 400:
        raise Ga4HttpError(
            f"GA4 Admin property fetch failed: HTTP {response.status_code}",
            status_code=response.status_code,
        )
    data = response.json()
    return {
        "property_id": data.get("name") or prop,
        "timezone": data.get("timeZone") or data.get("timezone"),
        "currency": data.get("currencyCode") or data.get("currency"),
    }


def rotate_binding_for_property_change(
    db: Session,
    *,
    site: Site,
    old_binding: SiteGoogleBinding,
    property_id: str,
    property_timezone: str,
    property_currency: str,
    config: SiteConfigVersion,
) -> tuple[SiteGoogleBinding, SiteConfigVersion]:
    """Create new binding UUID+version and new SiteConfigVersion; never silent rewrite."""
    now = datetime.now(timezone.utc)
    old_binding.valid_to = now
    new_binding = SiteGoogleBinding(
        id=uuid.uuid4(),
        site_id=site.id,
        gsc_site_url=old_binding.gsc_site_url,
        ga4_property_id=property_id,
        ga4_property_currency=property_currency,
        ga4_property_timezone=property_timezone,
        binding_version=int(old_binding.binding_version) + 1,
        valid_from=now,
        valid_to=None,
    )
    db.add(new_binding)
    db.flush()

    snap = dict(config.snapshot_json)
    defs = list(snap.get("conversion_definitions") or [])
    pages = list(snap.get("money_pages") or [])
    profile = dict(snap.get("business_profile") or {})
    new_cfg = save_site_config(
        db,
        site_id=site.id,
        business_profile=profile,
        conversion_definitions=defs,
        money_pages=pages,
        identity_rules_version=config.identity_rules_version,
        ga4_binding_id=new_binding.id,
        ga4_binding_version=new_binding.binding_version,
    )
    # Invalidate unique scopes that pointed at the previous binding via old config.
    for d in defs:
        try:
            def_id = uuid.UUID(str(d["id"]))
        except (KeyError, ValueError):
            continue
        invalidate_scope_head(
            db,
            site_id=site.id,
            conversion_definition_id=def_id,
            config_version=config.version,
            reason="binding_change",
        )  # returns (head, outbox); ignored on binding rotate
    return new_binding, new_cfg


def prepare_ga4_sync(
    db: Session,
    *,
    site_id: uuid.UUID,
    client: httpx.Client,
    sleep: Callable[[float], None],
    credential_encrypt_key: str | None = None,
    property_metadata: dict[str, Any] | None = None,
) -> Ga4SyncPrep:
    site = db.get(Site, site_id)
    if site is None:
        raise Ga4SyncError(f"Unknown site_id={site_id}")
    binding = _current_binding(db, site_id)
    config = _latest_config(db, site_id)
    cred = _load_credential(db, site_id)
    encrypt_key = credential_encrypt_key or get_settings().credential_encrypt_key
    if not encrypt_key:
        raise Ga4SyncError("CREDENTIAL_ENCRYPT_KEY is not configured")
    token = _access_token(
        db, cred, client=client, sleep=sleep, encrypt_key=encrypt_key
    )

    meta = property_metadata
    if meta is None:
        meta = fetch_property_metadata(
            client=client,
            sleep=sleep,
            access_token=token,
            property_id=binding.ga4_property_id or "",
        )

    prop_id = str(meta.get("property_id") or binding.ga4_property_id)
    prop_tz = str(meta.get("timezone") or binding.ga4_property_timezone or "")
    prop_cur = str(meta.get("currency") or binding.ga4_property_currency or "").upper()

    binding_changed = (
        prop_id != (binding.ga4_property_id or "")
        or prop_tz != (binding.ga4_property_timezone or "")
        or prop_cur != (binding.ga4_property_currency or "").upper()
    )
    if binding_changed:
        binding, config = rotate_binding_for_property_change(
            db,
            site=site,
            old_binding=binding,
            property_id=prop_id,
            property_timezone=prop_tz,
            property_currency=prop_cur,
            config=config,
        )

    tz_mismatch = (binding.ga4_property_timezone or "") != site.timezone

    return Ga4SyncPrep(
        site_id=site_id,
        site_timezone=site.timezone,
        site_currency=site.currency,
        binding_id=binding.id,
        binding_version=binding.binding_version,
        property_id=binding.ga4_property_id or prop_id,
        property_timezone=binding.ga4_property_timezone or prop_tz,
        property_currency=(binding.ga4_property_currency or prop_cur).upper(),
        config_version=config.version,
        conversion_definitions=list(config.snapshot_json.get("conversion_definitions") or []),
        identity_rules_version=config.identity_rules_version,
        access_token=token,
        encrypt_key=encrypt_key,
        credential_id=cred.id,
        timezone_mismatch=tz_mismatch,
    )


def _quality_from_report(payload: dict[str, Any]) -> dict[str, Any]:
    flags: dict[str, Any] = {}
    if payload.get("metadata", {}).get("samplingMetadatas") or payload.get(
        "samplingMetadatas"
    ):
        flags["sampling"] = True
    if payload.get("metadata", {}).get("dataLossFromOtherRow") or payload.get(
        "dataLossFromOtherRow"
    ):
        flags["data_loss_from_other"] = True
        flags["(other)"] = True
    trunc = payload.get("metadata", {}).get("dataTruncationReasons") or payload.get(
        "dataTruncationReasons"
    )
    if trunc:
        flags["truncated"] = True
        flags["dataTruncationReasons"] = trunc
    if payload.get("metadata", {}).get("subjectToThresholding") or payload.get(
        "subjectToThresholding"
    ):
        flags["thresholding"] = True
    if payload.get("metadata", {}).get("schemaRestrictionResponse") or payload.get(
        "schemaRestrictionResponse"
    ):
        flags["schema_restriction"] = True
    return flags


def _parse_run_report_rows(payload: dict[str, Any]) -> list[dict[str, Any]]:
    rows_out: list[dict[str, Any]] = []
    for row in payload.get("rows") or []:
        dims = [d.get("value", "") for d in row.get("dimensionValues") or []]
        mets = [m.get("value", "0") for m in row.get("metricValues") or []]
        # Expect landingPage + sessionDefaultChannelGroup + eventName
        raw_path = dims[0] if len(dims) > 0 else "/"
        channel = dims[1] if len(dims) > 1 else "(not set)"
        event_name = dims[2] if len(dims) > 2 else ""
        sessions = int(float(mets[0])) if len(mets) > 0 else 0
        event_count = int(float(mets[1])) if len(mets) > 1 else 0
        actual_value = Decimal(str(mets[2])) if len(mets) > 2 and mets[2] not in ("", None) else None
        rows_out.append(
            {
                "raw_path": raw_path,
                "channel_group": channel,
                "event_name": event_name,
                "sessions": sessions,
                "event_count": event_count,
                "actual_value": actual_value,
            }
        )
    return rows_out


def fetch_ga4_day_report(
    prep: Ga4SyncPrep,
    *,
    day: date,
    client: httpx.Client,
    sleep: Callable[[float], None],
    page_size: int = DEFAULT_PAGE_SIZE,
) -> FetchedGa4Day:
    prop = (
        prep.property_id
        if prep.property_id.startswith("properties/")
        else f"properties/{prep.property_id}"
    )
    url = DATA_RUN_REPORT_URL.format(property=prop)
    body = {
        "dateRanges": [{"startDate": day.isoformat(), "endDate": day.isoformat()}],
        "dimensions": [
            {"name": "landingPage"},
            {"name": "sessionDefaultChannelGroup"},
            {"name": "eventName"},
        ],
        "metrics": [
            {"name": "sessions"},
            {"name": "eventCount"},
            {"name": "eventValue"},
        ],
        "limit": page_size,
        "offset": 0,
    }
    all_rows: list[dict[str, Any]] = []
    quality: dict[str, Any] = {}
    status = "complete"
    offset = 0
    while True:
        body["offset"] = offset
        response = ga4_request_with_backoff(
            client,
            "POST",
            url,
            sleep=sleep,
            headers={"Authorization": f"Bearer {prep.access_token}"},
            json=body,
        )
        if response.status_code >= 400:
            return FetchedGa4Day(
                day=day,
                rows=all_rows,
                status="failed",
                quality_flags={"failed": True, "http_status": response.status_code},
                unique_five_ready=False,
            )
        payload = response.json()
        quality.update(_quality_from_report(payload))
        page_rows = _parse_run_report_rows(payload)
        all_rows.extend(page_rows)
        row_count = int(payload.get("rowCount") or len(page_rows))
        if len(page_rows) < page_size or offset + len(page_rows) >= row_count:
            break
        if len(page_rows) == page_size:
            # Full page — continue; if next fails we mark partial
            offset += page_size
            continue
        break

    if quality.get("truncated") or quality.get("sampling") or quality.get(
        "data_loss_from_other"
    ):
        status = "partial"
    if prep.timezone_mismatch:
        status = "partial"
        quality["timezone_mismatch"] = True

    return FetchedGa4Day(
        day=day,
        rows=all_rows,
        status=status,
        quality_flags=quality,
        # Without BigQuery / event-level export, unique five is not ready.
        unique_five_ready=False,
    )


def fetch_ga4_slices(
    prep: Ga4SyncPrep,
    *,
    start_date: date,
    end_date: date,
    client: httpx.Client,
    sleep: Callable[[float], None],
    page_size: int = DEFAULT_PAGE_SIZE,
    injected_days: Sequence[FetchedGa4Day] | None = None,
) -> list[FetchedGa4Day]:
    if end_date < start_date:
        raise Ga4SyncError("end_date must be >= start_date")
    if injected_days is not None:
        return list(injected_days)
    return [
        fetch_ga4_day_report(
            prep, day=day, client=client, sleep=sleep, page_size=page_size
        )
        for day in _daterange(start_date, end_date)
    ]


def _upsert_landing_rows(
    db: Session,
    *,
    site_id: uuid.UUID,
    day: date,
    ga4_binding_id: uuid.UUID,
    timezone_at_write: str,
    source_currency: str | None,
    sync_batch_id: uuid.UUID,
    rows: list[dict[str, Any]],
    identity_resolver: IdentityResolver | None = None,
    site_domain: str = "",
) -> tuple[list[dict[str, Any]], set[tuple[str, str, str]]]:
    keep: set[tuple[str, str, str]] = set()
    summary: list[dict[str, Any]] = []
    now = datetime.now(timezone.utc)
    for row in rows:
        raw_path = str(row.get("raw_path") or "")
        channel = str(row.get("channel_group") or "")
        event_name = str(row.get("event_name") or "")
        if not raw_path or not event_name:
            continue
        keep.add((raw_path, channel, event_name))
        sessions = int(row.get("sessions") or 0)
        event_count = int(row.get("event_count") or 0)
        actual_value = row.get("actual_value")
        if actual_value is not None and not isinstance(actual_value, Decimal):
            actual_value = Decimal(str(actual_value))
        identity_id = None
        if identity_resolver is not None:
            raw_url = (
                raw_path
                if raw_path.startswith(("http://", "https://"))
                else f"https://{site_domain}{raw_path}"
            )
            identity_id = identity_resolver.resolve(raw_url)
        values: dict[str, Any] = dict(
            id=uuid.uuid4(),
            site_id=site_id,
            date=day,
            raw_path=raw_path,
            channel_group=channel,
            event_name=event_name,
            ga4_binding_id=ga4_binding_id,
            sync_batch_id=sync_batch_id,
            sessions=sessions,
            event_count=event_count,
            actual_value=actual_value,
            source_currency=source_currency,
            timezone_at_write=timezone_at_write,
            created_at=now,
            updated_at=now,
        )
        if identity_id is not None:
            values["url_identity_id"] = identity_id
        stmt = insert(Ga4LandingEventDaily).values(**values)
        set_: dict[str, Any] = {
            "sessions": stmt.excluded.sessions,
            "event_count": stmt.excluded.event_count,
            "actual_value": stmt.excluded.actual_value,
            "source_currency": stmt.excluded.source_currency,
            "timezone_at_write": stmt.excluded.timezone_at_write,
            "sync_batch_id": stmt.excluded.sync_batch_id,
            "updated_at": now,
        }
        if identity_id is not None:
            set_["url_identity_id"] = stmt.excluded.url_identity_id
        stmt = stmt.on_conflict_do_update(
            constraint="uq_ga4_landing_event_daily_dims",
            set_=set_,
        )
        db.execute(stmt)
        summary.append(
            {
                "raw_path": raw_path,
                "channel_group": channel,
                "event_name": event_name,
                "sessions": sessions,
                "event_count": event_count,
            }
        )
    db.flush()
    return summary, keep


def _delete_landing_ghosts(
    db: Session,
    *,
    site_id: uuid.UUID,
    day: date,
    ga4_binding_id: uuid.UUID,
    keep: set[tuple[str, str, str]],
) -> list[dict[str, str]]:
    existing = db.execute(
        select(
            Ga4LandingEventDaily.raw_path,
            Ga4LandingEventDaily.channel_group,
            Ga4LandingEventDaily.event_name,
        ).where(
            Ga4LandingEventDaily.site_id == site_id,
            Ga4LandingEventDaily.date == day,
            Ga4LandingEventDaily.ga4_binding_id == ga4_binding_id,
        )
    ).all()
    ghosts = sorted(
        (p, c, e) for p, c, e in existing if (p, c, e) not in keep
    )
    for raw_path, channel, event_name in ghosts:
        db.execute(
            delete(Ga4LandingEventDaily).where(
                Ga4LandingEventDaily.site_id == site_id,
                Ga4LandingEventDaily.date == day,
                Ga4LandingEventDaily.ga4_binding_id == ga4_binding_id,
                Ga4LandingEventDaily.raw_path == raw_path,
                Ga4LandingEventDaily.channel_group == channel,
                Ga4LandingEventDaily.event_name == event_name,
            )
        )
    return [
        {"raw_path": p, "channel_group": c, "event_name": e} for p, c, e in ghosts
    ]


def apply_ga4_slices(
    db: Session,
    prep: Ga4SyncPrep,
    slices: Sequence[FetchedGa4Day],
    *,
    sync_batch_id: uuid.UUID,
    channel: str = "organic",
    window_days: int = 28,
) -> dict[str, Any]:
    """Short-txn writes: upsert daily (+ghost delete), coverage, scope proof, defs, enqueue."""
    resolver = IdentityResolver(
        db, site_id=prep.site_id, identity_rules_version=prep.identity_rules_version
    )
    site = db.get(Site, prep.site_id)
    site_domain = (site.domain if site is not None else "") or ""
    coverage_summary: list[dict[str, Any]] = []
    batch_outbox_ids: list[uuid.UUID] = []
    slice_meta: list[tuple[Any, str, dict[str, Any], bool]] = []

    for slice_ in slices:
        status = slice_.status
        if prep.timezone_mismatch and status == "complete":
            status = "partial"
        quality = dict(slice_.quality_flags)
        summary_rows, keep = _upsert_landing_rows(
            db,
            site_id=prep.site_id,
            day=slice_.day,
            ga4_binding_id=prep.binding_id,
            timezone_at_write=prep.property_timezone,
            source_currency=prep.property_currency,
            sync_batch_id=sync_batch_id,
            rows=slice_.rows,
            identity_resolver=resolver,
            site_domain=site_domain,
        )
        deleted_summary: list[dict[str, str]] = []
        if status == "complete":
            deleted_summary = _delete_landing_ghosts(
                db,
                site_id=prep.site_id,
                day=slice_.day,
                ga4_binding_id=prep.binding_id,
                keep=keep,
            )

        fp = content_fingerprint(
            {
                "dataset": DATASET_GA4_LANDING_EVENT,
                "day": slice_.day.isoformat(),
                "binding_id": str(prep.binding_id),
                "rows": summary_rows,
                "deletes": deleted_summary,
                "status": status,
            }
        )
        pointer = record_coverage(
            db,
            site_id=prep.site_id,
            source="ga4",
            dataset=DATASET_GA4_LANDING_EVENT,
            day=slice_.day,
            status=status,
            sync_batch_id=sync_batch_id,
            batch_fingerprint=fp,
            quality_flags=quality,
            ga4_binding_id=prep.binding_id,
            ga4_binding_version=prep.binding_version,
            reason=(
                None
                if status == "complete"
                else (
                    "timezone_mismatch"
                    if prep.timezone_mismatch
                    else "ga4_quality_or_incomplete"
                )
            ),
        )

        # Source coverage change invalidates unique scope proofs for this config.
        if pointer.coverage_generation > 1:
            for d in prep.conversion_definitions:
                try:
                    def_id = uuid.UUID(str(d["id"]))
                except (KeyError, ValueError):
                    continue
                _head, outbox = invalidate_scope_head(
                    db,
                    site_id=prep.site_id,
                    conversion_definition_id=def_id,
                    config_version=prep.config_version,
                    reason="source_coverage_change",
                    affected_dates=[slice_.day],
                    channel=channel,
                    window_days=window_days,
                )
                if outbox is not None and outbox.id not in batch_outbox_ids:
                    batch_outbox_ids.append(outbox.id)

        slice_meta.append(
            (slice_.day, status, quality, bool(slice_.unique_five_ready))
        )
        coverage_summary.append(
            {
                "day": slice_.day.isoformat(),
                "dataset": DATASET_GA4_LANDING_EVENT,
                "status": status,
                "deleted_count": len(deleted_summary),
                "coverage_generation": int(pointer.coverage_generation),
            }
        )

    # Advance scope head when landing coverage is complete and fingerprint validates.
    reconcile_unique_scope_proofs(
        db,
        site_id=prep.site_id,
        config_version=prep.config_version,
        definitions=prep.conversion_definitions,
        ga4_binding_id=prep.binding_id,
        ga4_binding_version=prep.binding_version,
        property_id=prep.property_id,
        property_timezone=prep.property_timezone,
    )

    # Evaluate definitions after scope proofs so unique days can become complete.
    for day, status, quality, unique_five_ready in slice_meta:
        evaluate_definitions_for_day(
            db,
            site_id=prep.site_id,
            day=day,
            config_version=prep.config_version,
            definitions=prep.conversion_definitions,
            quality_flags=quality,
            source_status=status,
            unique_five_ready=unique_five_ready,
            timezone_mismatch=prep.timezone_mismatch,
        )
        # event_count path: landing_event_daily → conversion_daily (no raw attribution).
        materialize_event_count_conversions_for_day(
            db,
            site_id=prep.site_id,
            day=day,
            config_version=prep.config_version,
            definitions=prep.conversion_definitions,
            ga4_binding_id=prep.binding_id,
            quality_flags=quality,
            unique_five_ready=unique_five_ready,
            source_currency=prep.property_currency,
        )

    mark_stale_and_enqueue(
        db,
        site_id=prep.site_id,
        channel=channel,
        window_days=window_days,
        reason_codes=["sync_ga4"],
        trigger_refs=[{"sync_batch_id": str(sync_batch_id)}],
        blocking_ga4_outbox_ids=batch_outbox_ids,
        stale_reason="ga4_coverage_changed",
    )
    db.flush()
    return {
        "sync_batch_id": sync_batch_id,
        "site_id": prep.site_id,
        "binding_id": prep.binding_id,
        "binding_version": prep.binding_version,
        "config_version": prep.config_version,
        "coverage": coverage_summary,
        "blocking_ga4_outbox_ids": [str(i) for i in batch_outbox_ids],
    }


def sync_ga4_site(
    db: Session | None = None,
    *,
    session_factory: sessionmaker | Callable[[], Any] | None = None,
    site_id: uuid.UUID,
    start_date: date,
    end_date: date,
    http_client: httpx.Client | None = None,
    sleep: Callable[[float], None] | None = None,
    page_size: int = DEFAULT_PAGE_SIZE,
    credential_encrypt_key: str | None = None,
    sync_batch_id: uuid.UUID | None = None,
    channel: str = "organic",
    window_days: int = 28,
    property_metadata: dict[str, Any] | None = None,
    injected_days: Sequence[FetchedGa4Day] | None = None,
) -> dict[str, Any]:
    """Fetch GA4 outside write txn; apply daily+coverage+definition status atomically."""
    if db is None and session_factory is None:
        raise Ga4SyncError("db or session_factory is required")
    if end_date < start_date:
        raise Ga4SyncError("end_date must be >= start_date")

    sleep_fn = time.sleep if sleep is None else sleep
    batch_id = sync_batch_id or uuid.uuid4()
    owns_client = http_client is None
    client = http_client or httpx.Client(timeout=60.0)

    try:
        if session_factory is not None:
            with session_factory() as prep_db:
                with prep_db.begin():
                    prep = prepare_ga4_sync(
                        prep_db,
                        site_id=site_id,
                        client=client,
                        sleep=sleep_fn,
                        credential_encrypt_key=credential_encrypt_key,
                        property_metadata=property_metadata,
                    )
            slices = fetch_ga4_slices(
                prep,
                start_date=start_date,
                end_date=end_date,
                client=client,
                sleep=sleep_fn,
                page_size=page_size,
                injected_days=injected_days,
            )
            with session_factory() as write_db:
                with write_db.begin():
                    return apply_ga4_slices(
                        write_db,
                        prep,
                        slices,
                        sync_batch_id=batch_id,
                        channel=channel,
                        window_days=window_days,
                    )

        assert db is not None
        prep = prepare_ga4_sync(
            db,
            site_id=site_id,
            client=client,
            sleep=sleep_fn,
            credential_encrypt_key=credential_encrypt_key,
            property_metadata=property_metadata,
        )
        slices = fetch_ga4_slices(
            prep,
            start_date=start_date,
            end_date=end_date,
            client=client,
            sleep=sleep_fn,
            page_size=page_size,
            injected_days=injected_days,
        )
        return apply_ga4_slices(
            db,
            prep,
            slices,
            sync_batch_id=batch_id,
            channel=channel,
            window_days=window_days,
        )
    finally:
        if owns_client:
            client.close()


__all__ = [
    "FetchedGa4Day",
    "Ga4HttpError",
    "Ga4SyncError",
    "Ga4SyncPrep",
    "apply_ga4_slices",
    "fetch_ga4_slices",
    "fetch_property_metadata",
    "ga4_request_with_backoff",
    "prepare_ga4_sync",
    "rotate_binding_for_property_change",
    "sync_ga4_site",
    "DATASET_GA4_LANDING_EVENT",
]
