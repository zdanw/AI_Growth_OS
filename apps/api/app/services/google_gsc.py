"""Google Search Console Search Analytics sync (Task 10)."""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any
from urllib.parse import quote

import httpx
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker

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
from app.services.url_identity import IdentityResolver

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


@dataclass(frozen=True)
class GscSyncPrep:
    site_id: uuid.UUID
    timezone: str
    gsc_site_url: str
    credential_id: uuid.UUID
    access_token: str
    encrypt_key: str


@dataclass(frozen=True)
class FetchedDatasetSlice:
    day: date
    dataset: str
    dimensions: tuple[str, ...]
    rows: list[dict[str, Any]]
    status: str
    quality_flags: dict[str, Any]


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
    if not settings.google_client_id or not settings.google_client_secret:
        raise GscSyncError(
            "GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET are required to refresh access token"
        )

    refresh = decrypt_secret(cred.encrypted_refresh_token, encrypt_key)  # type: ignore[arg-type]
    response = gsc_request_with_backoff(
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
    """Return (rows, coverage_status, quality_flags). HTTP only — no DB."""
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


def _page_keys_ok(keys: Sequence[Any]) -> bool:
    return bool(keys) and bool(str(keys[0]).strip())


def _query_keys_ok(keys: Sequence[Any]) -> bool:
    return bool(keys) and bool(str(keys[0]).strip())


def _query_page_keys_ok(keys: Sequence[Any]) -> bool:
    return (
        len(keys) >= 2
        and bool(str(keys[0]).strip())
        and bool(str(keys[1]).strip())
    )


def _upsert_page_rows(
    db: Session,
    *,
    site_id: uuid.UUID,
    day: date,
    timezone_at_write: str,
    sync_batch_id: uuid.UUID,
    rows: Sequence[dict[str, Any]],
    identity_resolver: IdentityResolver | None = None,
) -> tuple[list[dict[str, Any]], set[str]]:
    summary: list[dict[str, Any]] = []
    keep: set[str] = set()
    for row in rows:
        keys = row.get("keys") or []
        if not _page_keys_ok(keys):
            continue
        raw_url = str(keys[0])
        clicks = int(row.get("clicks") or 0)
        impressions = int(row.get("impressions") or 0)
        ctr = _metric_decimal(row.get("ctr"), "0.000001")
        position = _metric_decimal(row.get("position"), "0.0001")
        identity_id = (
            identity_resolver.resolve(raw_url) if identity_resolver else None
        )
        values: dict[str, Any] = dict(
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
        if identity_id is not None:
            values["url_identity_id"] = identity_id
        stmt = insert(GscPageDaily).values(**values)
        set_: dict[str, Any] = {
            "clicks": stmt.excluded.clicks,
            "impressions": stmt.excluded.impressions,
            "ctr": stmt.excluded.ctr,
            "position": stmt.excluded.position,
            "timezone_at_write": stmt.excluded.timezone_at_write,
            "sync_batch_id": stmt.excluded.sync_batch_id,
            "updated_at": datetime.now(timezone.utc),
        }
        if identity_id is not None:
            set_["url_identity_id"] = stmt.excluded.url_identity_id
        stmt = stmt.on_conflict_do_update(
            constraint="uq_gsc_page_daily_site_date_url",
            set_=set_,
        )
        db.execute(stmt)
        keep.add(raw_url)
        summary.append(
            {
                "raw_url": raw_url,
                "clicks": clicks,
                "impressions": impressions,
                "ctr": str(ctr) if ctr is not None else None,
                "position": str(position) if position is not None else None,
            }
        )
    return summary, keep


def _upsert_query_rows(
    db: Session,
    *,
    site_id: uuid.UUID,
    day: date,
    timezone_at_write: str,
    sync_batch_id: uuid.UUID,
    rows: Sequence[dict[str, Any]],
) -> tuple[list[dict[str, Any]], set[str]]:
    summary: list[dict[str, Any]] = []
    keep: set[str] = set()
    for row in rows:
        keys = row.get("keys") or []
        if not _query_keys_ok(keys):
            continue
        query = str(keys[0])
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
        keep.add(query)
        summary.append(
            {
                "query": query,
                "clicks": clicks,
                "impressions": impressions,
                "ctr": str(ctr) if ctr is not None else None,
                "position": str(position) if position is not None else None,
            }
        )
    return summary, keep


def _upsert_query_page_rows(
    db: Session,
    *,
    site_id: uuid.UUID,
    day: date,
    timezone_at_write: str,
    sync_batch_id: uuid.UUID,
    rows: Sequence[dict[str, Any]],
    identity_resolver: IdentityResolver | None = None,
) -> tuple[list[dict[str, Any]], set[tuple[str, str]]]:
    summary: list[dict[str, Any]] = []
    keep: set[tuple[str, str]] = set()
    for row in rows:
        keys = row.get("keys") or []
        if not _query_page_keys_ok(keys):
            continue
        query = str(keys[0])
        raw_url = str(keys[1])
        clicks = int(row.get("clicks") or 0)
        impressions = int(row.get("impressions") or 0)
        ctr = _metric_decimal(row.get("ctr"), "0.000001")
        position = _metric_decimal(row.get("position"), "0.0001")
        identity_id = (
            identity_resolver.resolve(raw_url) if identity_resolver else None
        )
        values: dict[str, Any] = dict(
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
        if identity_id is not None:
            values["url_identity_id"] = identity_id
        stmt = insert(GscQueryPageDaily).values(**values)
        set_: dict[str, Any] = {
            "clicks": stmt.excluded.clicks,
            "impressions": stmt.excluded.impressions,
            "ctr": stmt.excluded.ctr,
            "position": stmt.excluded.position,
            "timezone_at_write": stmt.excluded.timezone_at_write,
            "sync_batch_id": stmt.excluded.sync_batch_id,
            "updated_at": datetime.now(timezone.utc),
        }
        if identity_id is not None:
            set_["url_identity_id"] = stmt.excluded.url_identity_id
        stmt = stmt.on_conflict_do_update(
            constraint="uq_gsc_query_page_daily_site_date_query_url",
            set_=set_,
        )
        db.execute(stmt)
        keep.add((query, raw_url))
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
    return summary, keep


def _delete_page_ghosts(
    db: Session, *, site_id: uuid.UUID, day: date, keep: set[str]
) -> list[str]:
    existing = db.scalars(
        select(GscPageDaily.raw_url).where(
            GscPageDaily.site_id == site_id, GscPageDaily.date == day
        )
    ).all()
    ghosts = sorted(u for u in existing if u not in keep)
    if ghosts:
        db.execute(
            delete(GscPageDaily).where(
                GscPageDaily.site_id == site_id,
                GscPageDaily.date == day,
                GscPageDaily.raw_url.in_(ghosts),
            )
        )
    return ghosts


def _delete_query_ghosts(
    db: Session, *, site_id: uuid.UUID, day: date, keep: set[str]
) -> list[str]:
    existing = db.scalars(
        select(GscQueryDaily.query).where(
            GscQueryDaily.site_id == site_id, GscQueryDaily.date == day
        )
    ).all()
    ghosts = sorted(q for q in existing if q not in keep)
    if ghosts:
        db.execute(
            delete(GscQueryDaily).where(
                GscQueryDaily.site_id == site_id,
                GscQueryDaily.date == day,
                GscQueryDaily.query.in_(ghosts),
            )
        )
    return ghosts


def _delete_query_page_ghosts(
    db: Session,
    *,
    site_id: uuid.UUID,
    day: date,
    keep: set[tuple[str, str]],
) -> list[dict[str, str]]:
    existing = db.execute(
        select(GscQueryPageDaily.query, GscQueryPageDaily.raw_url).where(
            GscQueryPageDaily.site_id == site_id, GscQueryPageDaily.date == day
        )
    ).all()
    ghosts = sorted((q, u) for q, u in existing if (q, u) not in keep)
    for query, raw_url in ghosts:
        db.execute(
            delete(GscQueryPageDaily).where(
                GscQueryPageDaily.site_id == site_id,
                GscQueryPageDaily.date == day,
                GscQueryPageDaily.query == query,
                GscQueryPageDaily.raw_url == raw_url,
            )
        )
    return [{"query": q, "raw_url": u} for q, u in ghosts]


def prepare_gsc_sync(
    db: Session,
    *,
    site_id: uuid.UUID,
    client: httpx.Client,
    sleep: Callable[[float], None],
    credential_encrypt_key: str | None = None,
) -> GscSyncPrep:
    """Load site/binding/credential and resolve access token (may HTTP-refresh)."""
    site = db.get(Site, site_id)
    if site is None:
        raise GscSyncError(f"Unknown site_id={site_id}")
    binding = _current_binding(db, site_id)
    cred = _load_credential(db, site_id)
    encrypt_key = credential_encrypt_key or get_settings().credential_encrypt_key
    if not encrypt_key:
        raise GscSyncError("CREDENTIAL_ENCRYPT_KEY is not configured")
    token = _access_token(
        db, cred, client=client, sleep=sleep, encrypt_key=encrypt_key
    )
    return GscSyncPrep(
        site_id=site_id,
        timezone=site.timezone,
        gsc_site_url=binding.gsc_site_url,  # type: ignore[arg-type]
        credential_id=cred.id,
        access_token=token,
        encrypt_key=encrypt_key,
    )


def fetch_gsc_slices(
    prep: GscSyncPrep,
    *,
    start_date: date,
    end_date: date,
    client: httpx.Client,
    sleep: Callable[[float], None],
    page_size: int = DEFAULT_PAGE_SIZE,
    datasets: Sequence[str] | None = None,
) -> list[FetchedDatasetSlice]:
    """HTTP-only pagination for all date×dataset pairs (no DB)."""
    if end_date < start_date:
        raise GscSyncError("end_date must be >= start_date")
    wanted = set(datasets) if datasets is not None else {d for d, _ in DATASET_SPECS}
    specs = [(name, dims) for name, dims in DATASET_SPECS if name in wanted]
    out: list[FetchedDatasetSlice] = []
    for day in _daterange(start_date, end_date):
        for dataset, dimensions in specs:
            rows, status, quality = _fetch_dataset_rows(
                client=client,
                sleep=sleep,
                access_token=prep.access_token,
                gsc_site_url=prep.gsc_site_url,
                day=day,
                dimensions=dimensions,
                page_size=page_size,
            )
            if status == "complete" and quality.get("truncated"):
                status = "partial"
            out.append(
                FetchedDatasetSlice(
                    day=day,
                    dataset=dataset,
                    dimensions=dimensions,
                    rows=rows,
                    status=status,
                    quality_flags=quality,
                )
            )
    return out


def apply_gsc_slices(
    db: Session,
    prep: GscSyncPrep,
    slices: Sequence[FetchedDatasetSlice],
    *,
    sync_batch_id: uuid.UUID,
    channel: str = "organic",
    window_days: int = 28,
) -> dict[str, Any]:
    """Short-transaction writes: upsert, ghost-delete on complete, coverage, enqueue."""
    resolver = IdentityResolver(db, site_id=prep.site_id)
    coverage_summary: list[dict[str, Any]] = []
    for slice_ in slices:
        status = slice_.status
        quality = dict(slice_.quality_flags)
        deleted_summary: list[Any] = []

        if slice_.dataset == DATASET_GSC_PAGE:
            summary_rows, keep = _upsert_page_rows(
                db,
                site_id=prep.site_id,
                day=slice_.day,
                timezone_at_write=prep.timezone,
                sync_batch_id=sync_batch_id,
                rows=slice_.rows,
                identity_resolver=resolver,
            )
            if status == "complete":
                deleted_summary = _delete_page_ghosts(
                    db, site_id=prep.site_id, day=slice_.day, keep=keep
                )
        elif slice_.dataset == DATASET_GSC_QUERY:
            summary_rows, keep = _upsert_query_rows(
                db,
                site_id=prep.site_id,
                day=slice_.day,
                timezone_at_write=prep.timezone,
                sync_batch_id=sync_batch_id,
                rows=slice_.rows,
            )
            if status == "complete":
                deleted_summary = _delete_query_ghosts(
                    db, site_id=prep.site_id, day=slice_.day, keep=keep
                )
        elif slice_.dataset == DATASET_GSC_QUERY_PAGE:
            summary_rows, keep_qp = _upsert_query_page_rows(
                db,
                site_id=prep.site_id,
                day=slice_.day,
                timezone_at_write=prep.timezone,
                sync_batch_id=sync_batch_id,
                rows=slice_.rows,
                identity_resolver=resolver,
            )
            if status == "complete":
                deleted_summary = _delete_query_page_ghosts(
                    db, site_id=prep.site_id, day=slice_.day, keep=keep_qp
                )
        else:
            raise GscSyncError(f"Unknown dataset {slice_.dataset!r}")

        fp = content_fingerprint(
            {
                "dataset": slice_.dataset,
                "day": slice_.day.isoformat(),
                "rows": summary_rows,
                "deletes": deleted_summary,
                "status": status,
            }
        )
        record_coverage(
            db,
            site_id=prep.site_id,
            source="gsc",
            dataset=slice_.dataset,
            day=slice_.day,
            status=status,
            sync_batch_id=sync_batch_id,
            batch_fingerprint=fp,
            quality_flags=quality,
            reason=None if status == "complete" else "pagination_incomplete",
        )
        coverage_summary.append(
            {
                "day": slice_.day.isoformat(),
                "dataset": slice_.dataset,
                "status": status,
                "deleted_count": len(deleted_summary),
            }
        )

    mark_stale_and_enqueue(
        db,
        site_id=prep.site_id,
        channel=channel,
        window_days=window_days,
        reason_codes=["sync_gsc"],
        trigger_refs=[{"sync_batch_id": str(sync_batch_id)}],
        stale_reason="gsc_coverage_changed",
    )
    db.flush()
    return {
        "sync_batch_id": sync_batch_id,
        "site_id": prep.site_id,
        "coverage": coverage_summary,
    }


def sync_gsc_site(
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
    datasets: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Sync GSC: fetch HTTP outside write txn; apply upsert/delete/coverage atomically.

    - ``session_factory``: preferred — prepare (+token persist) in short txn, HTTP
      outside, apply in a second short txn.
    - ``db`` only: for in-test sessions — fetch before writes on the same session
      (caller owns the transaction).
    """
    if db is None and session_factory is None:
        raise GscSyncError("db or session_factory is required")
    if end_date < start_date:
        raise GscSyncError("end_date must be >= start_date")

    sleep_fn = time.sleep if sleep is None else sleep
    batch_id = sync_batch_id or uuid.uuid4()
    owns_client = http_client is None
    client = http_client or httpx.Client(timeout=60.0)

    try:
        if session_factory is not None:
            with session_factory() as prep_db:
                with prep_db.begin():
                    prep = prepare_gsc_sync(
                        prep_db,
                        site_id=site_id,
                        client=client,
                        sleep=sleep_fn,
                        credential_encrypt_key=credential_encrypt_key,
                    )
            slices = fetch_gsc_slices(
                prep,
                start_date=start_date,
                end_date=end_date,
                client=client,
                sleep=sleep_fn,
                page_size=page_size,
                datasets=datasets,
            )
            with session_factory() as write_db:
                with write_db.begin():
                    return apply_gsc_slices(
                        write_db,
                        prep,
                        slices,
                        sync_batch_id=batch_id,
                        channel=channel,
                        window_days=window_days,
                    )

        assert db is not None
        prep = prepare_gsc_sync(
            db,
            site_id=site_id,
            client=client,
            sleep=sleep_fn,
            credential_encrypt_key=credential_encrypt_key,
        )
        slices = fetch_gsc_slices(
            prep,
            start_date=start_date,
            end_date=end_date,
            client=client,
            sleep=sleep_fn,
            page_size=page_size,
            datasets=datasets,
        )
        return apply_gsc_slices(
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
