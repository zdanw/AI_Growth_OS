"""Google Search Console Search Analytics sync (Task 10)."""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable, Iterable, Sequence
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any
from urllib.parse import quote

import httpx
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import (
    GoogleCredential,
    GscPageDaily,
    GscQueryDaily,
    GscQueryPageDaily,
    Site,
    SiteGoogleBinding,
)
from app.security.token_crypto import decrypt_secret, encrypt_secret
from app.services.coverage import (
    DATASET_GSC_PAGE,
    DATASET_GSC_QUERY,
    DATASET_GSC_QUERY_PAGE,
    content_fingerprint,
    record_coverage,
)
from app.services.value_recompute import mark_stale_and_enqueue

SEARCH_ANALYTICS_URL = (
    "https://www.googleapis.com/webmasters/v3/sites/{site}/searchAnalytics/query"
)
TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
DEFAULT_PAGE_SIZE = 25000
DEFAULT_BACKOFF_BASE = 1.0
DEFAULT_MAX_ATTEMPTS = 5

DATASET_SPECS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (DATASET_GSC_PAGE, ("page",)),
    (DATASET_GSC_QUERY, ("query",)),
    (DATASET_GSC_QUERY_PAGE, ("query", "page")),
)


class GscSyncError(ValueError):
    """GSC sync failed."""


class GscHttpError(GscSyncError):
    """GSC HTTP exhausted retries or returned a fatal status."""

    def __init__(self, message: str, *, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


def gsc_request_with_backoff(
    client: httpx.Client,
    method: str,
    url: str,
    *,
    sleep: Callable[[float], None],
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    backoff_base: float = DEFAULT_BACKOFF_BASE,
    **kwargs: Any,
) -> httpx.Response:
    """POST/GET with exponential backoff on 429/5xx; honor Retry-After when present."""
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
    raise GscHttpError(
        f"GSC request failed after {max_attempts} attempts (last status={status})",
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
    if binding is None or not binding.gsc_site_url:
        raise GscSyncError("Site has no active GSC binding (gsc_site_url)")
    return binding


def _load_credential(db: Session, site_id: uuid.UUID) -> GoogleCredential:
    cred = db.scalar(select(GoogleCredential).where(GoogleCredential.site_id == site_id))
    if cred is None or not cred.encrypted_refresh_token:
        raise GscSyncError("Site has no Google refresh token")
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
    refresh = decrypt_secret(cred.encrypted_refresh_token, encrypt_key)  # type: ignore[arg-type]
    response = gsc_request_with_backoff(
        client,
        "POST",
        TOKEN_ENDPOINT,
        sleep=sleep,
        data={
            "client_id": settings.google_client_id or "unused-in-tests",
            "client_secret": settings.google_client_secret or "unused-in-tests",
            "refresh_token": refresh,
            "grant_type": "refresh_token",
        },
    )
    if response.status_code >= 400:
        raise GscHttpError(
            f"Token refresh failed: HTTP {response.status_code}",
            status_code=response.status_code,
        )
    payload = response.json()
    access = payload.get("access_token")
    if not access:
        raise GscSyncError("Token refresh response missing access_token")
    cred.encrypted_access_token = encrypt_secret(access, encrypt_key)
    expires_in = payload.get("expires_in")
    if expires_in is not None:
        cred.token_expiry = now + timedelta(seconds=int(expires_in))
    cred.updated_at = now
    db.flush()
    return access


def _fetch_dataset_rows(
    *,
    client: httpx.Client,
    sleep: Callable[[float], None],
    access_token: str,
    gsc_site_url: str,
    day: date,
    dimensions: Sequence[str],
    page_size: int,
) -> tuple[list[dict[str, Any]], str, dict[str, Any]]:
    """Return (rows, coverage_status, quality_flags)."""
    url = SEARCH_ANALYTICS_URL.format(site=quote(gsc_site_url, safe=""))
    headers = {"Authorization": f"Bearer {access_token}"}
    collected: list[dict[str, Any]] = []
    start_row = 0
    quality: dict[str, Any] = {"pages_fetched": 0}

    while True:
        body = {
            "startDate": day.isoformat(),
            "endDate": day.isoformat(),
            "dimensions": list(dimensions),
            "rowLimit": page_size,
            "startRow": start_row,
        }
        try:
            response = gsc_request_with_backoff(
                client,
                "POST",
                url,
                sleep=sleep,
                headers=headers,
                json=body,
            )
        except GscHttpError as exc:
            quality["truncated"] = True
            quality["http_status"] = exc.status_code
            if collected:
                return collected, "partial", quality
            raise

        if response.status_code >= 400:
            quality["truncated"] = True
            quality["http_status"] = response.status_code
            if collected:
                return collected, "partial", quality
            raise GscHttpError(
                f"Search Analytics HTTP {response.status_code}",
                status_code=response.status_code,
            )

        payload = response.json()
        rows = list(payload.get("rows") or [])
        quality["pages_fetched"] = int(quality["pages_fetched"]) + 1
        collected.extend(rows)

        if len(rows) < page_size:
            return collected, "complete", quality

        start_row += page_size

    # pragma: no cover
    return collected, "complete", quality


def _metric_decimal(value: Any, places: str) -> Decimal | None:
    if value is None:
        return None
    return Decimal(str(value)).quantize(Decimal(places))


def _upsert_page_rows(
    db: Session,
    *,
    site_id: uuid.UUID,
    day: date,
    timezone_at_write: str,
    sync_batch_id: uuid.UUID,
    rows: Sequence[dict[str, Any]],
) -> list[dict[str, Any]]:
    summary: list[dict[str, Any]] = []
    for row in rows:
        keys = row.get("keys") or []
        raw_url = str(keys[0]) if keys else ""
        clicks = int(row.get("clicks") or 0)
        impressions = int(row.get("impressions") or 0)
        ctr = _metric_decimal(row.get("ctr"), "0.000001")
        position = _metric_decimal(row.get("position"), "0.0001")
        stmt = insert(GscPageDaily).values(
            id=uuid.uuid4(),
            site_id=site_id,
            date=day,
            raw_url=raw_url,
            clicks=clicks,
            impressions=impressions,
            ctr=ctr,
            position=position,
            timezone_at_write=timezone_at_write,
            sync_batch_id=sync_batch_id,
        )
        stmt = stmt.on_conflict_do_update(
            constraint="uq_gsc_page_daily_site_date_url",
            set_={
                "clicks": stmt.excluded.clicks,
                "impressions": stmt.excluded.impressions,
                "ctr": stmt.excluded.ctr,
                "position": stmt.excluded.position,
                "timezone_at_write": stmt.excluded.timezone_at_write,
                "sync_batch_id": stmt.excluded.sync_batch_id,
                "updated_at": datetime.now(timezone.utc),
            },
        )
        db.execute(stmt)
        summary.append(
            {
                "raw_url": raw_url,
                "clicks": clicks,
                "impressions": impressions,
                "ctr": str(ctr) if ctr is not None else None,
                "position": str(position) if position is not None else None,
            }
        )
    return summary


def _upsert_query_rows(
    db: Session,
    *,
    site_id: uuid.UUID,
    day: date,
    timezone_at_write: str,
    sync_batch_id: uuid.UUID,
    rows: Sequence[dict[str, Any]],
) -> list[dict[str, Any]]:
    summary: list[dict[str, Any]] = []
    for row in rows:
        keys = row.get("keys") or []
        query = str(keys[0]) if keys else ""
        clicks = int(row.get("clicks") or 0)
        impressions = int(row.get("impressions") or 0)
        ctr = _metric_decimal(row.get("ctr"), "0.000001")
        position = _metric_decimal(row.get("position"), "0.0001")
        stmt = insert(GscQueryDaily).values(
            id=uuid.uuid4(),
            site_id=site_id,
            date=day,
            query=query,
            clicks=clicks,
            impressions=impressions,
            ctr=ctr,
            position=position,
            timezone_at_write=timezone_at_write,
            sync_batch_id=sync_batch_id,
        )
        stmt = stmt.on_conflict_do_update(
            constraint="uq_gsc_query_daily_site_date_query",
            set_={
                "clicks": stmt.excluded.clicks,
                "impressions": stmt.excluded.impressions,
                "ctr": stmt.excluded.ctr,
                "position": stmt.excluded.position,
                "timezone_at_write": stmt.excluded.timezone_at_write,
                "sync_batch_id": stmt.excluded.sync_batch_id,
                "updated_at": datetime.now(timezone.utc),
            },
        )
        db.execute(stmt)
        summary.append(
            {
                "query": query,
                "clicks": clicks,
                "impressions": impressions,
                "ctr": str(ctr) if ctr is not None else None,
                "position": str(position) if position is not None else None,
            }
        )
    return summary


def _upsert_query_page_rows(
    db: Session,
    *,
    site_id: uuid.UUID,
    day: date,
    timezone_at_write: str,
    sync_batch_id: uuid.UUID,
    rows: Sequence[dict[str, Any]],
) -> list[dict[str, Any]]:
    summary: list[dict[str, Any]] = []
    for row in rows:
        keys = row.get("keys") or []
        query = str(keys[0]) if len(keys) > 0 else ""
        raw_url = str(keys[1]) if len(keys) > 1 else ""
        clicks = int(row.get("clicks") or 0)
        impressions = int(row.get("impressions") or 0)
        ctr = _metric_decimal(row.get("ctr"), "0.000001")
        position = _metric_decimal(row.get("position"), "0.0001")
        stmt = insert(GscQueryPageDaily).values(
            id=uuid.uuid4(),
            site_id=site_id,
            date=day,
            query=query,
            raw_url=raw_url,
            clicks=clicks,
            impressions=impressions,
            ctr=ctr,
            position=position,
            timezone_at_write=timezone_at_write,
            sync_batch_id=sync_batch_id,
        )
        stmt = stmt.on_conflict_do_update(
            constraint="uq_gsc_query_page_daily_site_date_query_url",
            set_={
                "clicks": stmt.excluded.clicks,
                "impressions": stmt.excluded.impressions,
                "ctr": stmt.excluded.ctr,
                "position": stmt.excluded.position,
                "timezone_at_write": stmt.excluded.timezone_at_write,
                "sync_batch_id": stmt.excluded.sync_batch_id,
                "updated_at": datetime.now(timezone.utc),
            },
        )
        db.execute(stmt)
        summary.append(
            {
                "query": query,
                "raw_url": raw_url,
                "clicks": clicks,
                "impressions": impressions,
                "ctr": str(ctr) if ctr is not None else None,
                "position": str(position) if position is not None else None,
            }
        )
    return summary


_UPSERT = {
    DATASET_GSC_PAGE: _upsert_page_rows,
    DATASET_GSC_QUERY: _upsert_query_rows,
    DATASET_GSC_QUERY_PAGE: _upsert_query_page_rows,
}


def sync_gsc_site(
    db: Session,
    *,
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
    datasets: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Sync GSC Search Analytics into daily tables with per-dataset coverage.

    Writes for all date×dataset pairs plus final value enqueue share the caller's
    DB transaction. Only API-returned rows are upserted (no zero hole-fill).
    """
    if end_date < start_date:
        raise GscSyncError("end_date must be >= start_date")

    site = db.get(Site, site_id)
    if site is None:
        raise GscSyncError(f"Unknown site_id={site_id}")

    binding = _current_binding(db, site_id)
    cred = _load_credential(db, site_id)
    encrypt_key = credential_encrypt_key or get_settings().credential_encrypt_key
    if not encrypt_key:
        raise GscSyncError("CREDENTIAL_ENCRYPT_KEY is not configured")

    sleep_fn = time.sleep if sleep is None else sleep
    batch_id = sync_batch_id or uuid.uuid4()
    wanted = set(datasets) if datasets is not None else {d for d, _ in DATASET_SPECS}
    specs = [(name, dims) for name, dims in DATASET_SPECS if name in wanted]

    owns_client = http_client is None
    client = http_client or httpx.Client(timeout=60.0)
    coverage_summary: list[dict[str, Any]] = []

    try:
        token = _access_token(
            db,
            cred,
            client=client,
            sleep=sleep_fn,
            encrypt_key=encrypt_key,
        )

        for day in _daterange(start_date, end_date):
            for dataset, dimensions in specs:
                rows, status, quality = _fetch_dataset_rows(
                    client=client,
                    sleep=sleep_fn,
                    access_token=token,
                    gsc_site_url=binding.gsc_site_url,  # type: ignore[arg-type]
                    day=day,
                    dimensions=dimensions,
                    page_size=page_size,
                )
                upsert = _UPSERT[dataset]
                summary_rows = upsert(
                    db,
                    site_id=site_id,
                    day=day,
                    timezone_at_write=site.timezone,
                    sync_batch_id=batch_id,
                    rows=rows,
                )
                fp = content_fingerprint(
                    {
                        "dataset": dataset,
                        "day": day.isoformat(),
                        "rows": summary_rows,
                        "status": status,
                    }
                )
                # complete forbidden when truncated flag present
                if status == "complete" and quality.get("truncated"):
                    status = "partial"
                record_coverage(
                    db,
                    site_id=site_id,
                    source="gsc",
                    dataset=dataset,
                    day=day,
                    status=status,
                    sync_batch_id=batch_id,
                    batch_fingerprint=fp,
                    quality_flags=quality,
                    reason=None if status == "complete" else "pagination_incomplete",
                )
                coverage_summary.append(
                    {"day": day.isoformat(), "dataset": dataset, "status": status}
                )

        mark_stale_and_enqueue(
            db,
            site_id=site_id,
            channel=channel,
            window_days=window_days,
            reason_codes=["sync_gsc"],
            trigger_refs=[{"sync_batch_id": str(batch_id)}],
            stale_reason="gsc_coverage_changed",
        )
        db.flush()
    finally:
        if owns_client:
            client.close()

    return {
        "sync_batch_id": batch_id,
        "site_id": site_id,
        "coverage": coverage_summary,
    }
