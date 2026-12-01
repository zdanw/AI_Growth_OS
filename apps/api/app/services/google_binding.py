"""List Google resources and persist GA4/GSC selection onto site bindings."""

from __future__ import annotations

import time
import uuid
from datetime import datetime, timezone
from typing import Any

import httpx
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.errors import api_error
from app.config import get_settings
from app.models import Site, SiteConfigVersion, SiteGoogleBinding
from app.services import google_ga4

GSC_SITES_URL = "https://www.googleapis.com/webmasters/v3/sites"
GA4_ACCOUNT_SUMMARIES_URL = (
    "https://analyticsadmin.googleapis.com/v1beta/accountSummaries"
)


def _active_binding(db: Session, site_id: uuid.UUID) -> SiteGoogleBinding | None:
    return db.scalar(
        select(SiteGoogleBinding)
        .where(
            SiteGoogleBinding.site_id == site_id,
            SiteGoogleBinding.valid_to.is_(None),
        )
        .order_by(SiteGoogleBinding.binding_version.desc())
        .limit(1)
    )


def _latest_config(db: Session, site_id: uuid.UUID) -> SiteConfigVersion | None:
    return db.scalar(
        select(SiteConfigVersion)
        .where(SiteConfigVersion.site_id == site_id)
        .order_by(SiteConfigVersion.version.desc())
        .limit(1)
    )


def _access_token_for_site(db: Session, site_id: uuid.UUID) -> str:
    settings = get_settings()
    cred = google_ga4._load_credential(db, site_id)
    with httpx.Client(timeout=30.0) as client:
        return google_ga4._access_token(
            db,
            cred,
            client=client,
            sleep=time.sleep,
            encrypt_key=settings.credential_encrypt_key,
        )


def _google_http_error_message(response: httpx.Response, *, fallback: str) -> str:
    try:
        payload = response.json()
        err = payload.get("error") if isinstance(payload, dict) else None
        if isinstance(err, dict) and err.get("message"):
            return str(err["message"])
    except Exception:
        pass
    return f"{fallback}: HTTP {response.status_code}"


def _google_get(
    url: str,
    *,
    access_token: str,
    params: dict[str, Any] | None = None,
    attempts: int = 3,
) -> httpx.Response:
    """GET Google API with short retries for transient SSL/connect failures."""
    headers = {"Authorization": f"Bearer {access_token}"}
    last_exc: Exception | None = None
    for attempt in range(attempts):
        try:
            with httpx.Client(timeout=30.0) as client:
                return client.get(url, headers=headers, params=params)
        except (httpx.ConnectError, httpx.TimeoutException, httpx.RemoteProtocolError) as exc:
            last_exc = exc
            if attempt + 1 < attempts:
                time.sleep(0.5 * (attempt + 1))
                continue
            break
    raise api_error(
        "google_api_error",
        f"Cannot reach Google API ({url.split('/')[2]}): {last_exc}",
        502,
    ) from last_exc


def fetch_gsc_sites(*, access_token: str) -> list[dict[str, str]]:
    response = _google_get(GSC_SITES_URL, access_token=access_token)
    if response.status_code >= 400:
        raise api_error(
            "google_api_error",
            _google_http_error_message(
                response, fallback="Failed to list GSC sites"
            ),
            400,
        )
    entries = response.json().get("siteEntry") or []
    return [
        {
            "site_url": str(row.get("siteUrl") or ""),
            "permission_level": str(row.get("permissionLevel") or ""),
        }
        for row in entries
        if row.get("siteUrl")
    ]


def fetch_ga4_properties(*, access_token: str) -> list[dict[str, str]]:
    response = _google_get(
        GA4_ACCOUNT_SUMMARIES_URL,
        access_token=access_token,
        params={"pageSize": 200},
    )
    if response.status_code >= 400:
        raise api_error(
            "google_api_error",
            _google_http_error_message(
                response, fallback="Failed to list GA4 properties"
            ),
            400,
        )
    out: list[dict[str, str]] = []
    for account in response.json().get("accountSummaries") or []:
        account_name = str(account.get("displayName") or account.get("account") or "")
        for prop in account.get("propertySummaries") or []:
            prop_id = prop.get("property")
            if not prop_id:
                continue
            out.append(
                {
                    "property_id": str(prop_id),
                    "display_name": str(prop.get("displayName") or prop_id),
                    "account_display_name": account_name,
                }
            )
    return out


def fetch_property_metadata_for_binding(*, property_id: str, access_token: str) -> dict[str, Any]:
    with httpx.Client(timeout=30.0) as client:
        return google_ga4.fetch_property_metadata(
            client=client,
            sleep=time.sleep,
            access_token=access_token,
            property_id=property_id,
        )


def _http_exception_message(exc: BaseException) -> str:
    detail = getattr(exc, "detail", None)
    if isinstance(detail, dict):
        err = detail.get("error")
        if isinstance(err, dict) and err.get("message"):
            return str(err["message"])
    return str(exc)


def list_google_resources(db: Session, *, site_id: uuid.UUID) -> dict[str, object]:
    if _active_binding(db, site_id) is None:
        raise api_error("validation_error", "Google binding required", 400)
    try:
        token = _access_token_for_site(db, site_id)
    except google_ga4.Ga4SyncError as exc:
        raise api_error("validation_error", str(exc), 400) from exc

    # Fetch independently so one disabled/unreachable Google API does not hide the other.
    errors: list[str] = []
    gsc_sites: list[dict[str, str]] = []
    ga4_properties: list[dict[str, str]] = []
    try:
        gsc_sites = fetch_gsc_sites(access_token=token)
    except HTTPException as exc:
        errors.append(_http_exception_message(exc))
    except httpx.HTTPError as exc:
        errors.append(f"GSC list failed: {exc}")
    try:
        ga4_properties = fetch_ga4_properties(access_token=token)
    except HTTPException as exc:
        errors.append(_http_exception_message(exc))
    except httpx.HTTPError as exc:
        errors.append(f"GA4 list failed: {exc}")

    if errors and not gsc_sites and not ga4_properties:
        raise api_error("google_api_error", " | ".join(errors), 502)
    return {
        "gsc_sites": gsc_sites,
        "ga4_properties": ga4_properties,
        "warnings": errors,
    }


def _rotate_binding_without_config(
    db: Session,
    *,
    site: Site,
    old_binding: SiteGoogleBinding,
    property_id: str,
    property_timezone: str,
    property_currency: str,
    gsc_site_url: str | None,
) -> SiteGoogleBinding:
    now = datetime.now(timezone.utc)
    old_binding.valid_to = now
    new_binding = SiteGoogleBinding(
        id=uuid.uuid4(),
        site_id=site.id,
        gsc_site_url=gsc_site_url if gsc_site_url is not None else old_binding.gsc_site_url,
        ga4_property_id=property_id,
        ga4_property_currency=property_currency,
        ga4_property_timezone=property_timezone,
        binding_version=int(old_binding.binding_version) + 1,
        valid_from=now,
        valid_to=None,
    )
    db.add(new_binding)
    db.flush()
    return new_binding


def update_google_binding(
    db: Session,
    *,
    site_id: uuid.UUID,
    gsc_site_url: str | None = None,
    ga4_property_id: str | None = None,
) -> SiteGoogleBinding:
    if gsc_site_url is None and ga4_property_id is None:
        raise api_error(
            "validation_error",
            "Provide gsc_site_url and/or ga4_property_id",
            422,
        )

    site = db.get(Site, site_id)
    if site is None:
        raise api_error("not_found", "Site not found", 404)

    binding = _active_binding(db, site_id)
    if binding is None:
        raise api_error("validation_error", "Google binding required", 400)

    try:
        token = _access_token_for_site(db, site_id)
    except google_ga4.Ga4SyncError as exc:
        raise api_error("validation_error", str(exc), 400) from exc

    if ga4_property_id is not None:
        prop = (
            ga4_property_id
            if ga4_property_id.startswith("properties/")
            else f"properties/{ga4_property_id}"
        )
        try:
            meta = fetch_property_metadata_for_binding(
                property_id=prop, access_token=token
            )
        except google_ga4.Ga4HttpError as exc:
            raise api_error("validation_error", str(exc), 400) from exc

        prop_id = str(meta.get("property_id") or prop)
        prop_tz = str(meta.get("timezone") or "")
        prop_cur = str(meta.get("currency") or "").upper()
        if not prop_tz or not prop_cur:
            raise api_error(
                "validation_error",
                "GA4 property metadata missing timezone or currency",
                400,
            )

        if binding.ga4_property_id and binding.ga4_property_id != prop_id:
            config = _latest_config(db, site_id)
            if config is not None:
                binding, _cfg = google_ga4.rotate_binding_for_property_change(
                    db,
                    site=site,
                    old_binding=binding,
                    property_id=prop_id,
                    property_timezone=prop_tz,
                    property_currency=prop_cur,
                    config=config,
                )
            else:
                binding = _rotate_binding_without_config(
                    db,
                    site=site,
                    old_binding=binding,
                    property_id=prop_id,
                    property_timezone=prop_tz,
                    property_currency=prop_cur,
                    gsc_site_url=gsc_site_url,
                )
            if gsc_site_url is not None:
                binding.gsc_site_url = gsc_site_url
        else:
            binding.ga4_property_id = prop_id
            binding.ga4_property_timezone = prop_tz
            binding.ga4_property_currency = prop_cur

    if gsc_site_url is not None:
        binding.gsc_site_url = gsc_site_url

    db.commit()
    db.refresh(binding)
    return binding
