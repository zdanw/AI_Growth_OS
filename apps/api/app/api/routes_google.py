from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.api.errors import api_error
from app.config import get_settings
from app.db import get_db
from app.models import Site, SiteGoogleBinding, User
from app.schemas.google import (
    DisconnectResponse,
    GoogleBindingOut,
    GoogleBindingUpdate,
    GoogleResourcesOut,
    OAuthStartResponse,
    RevokeResponse,
)
from app.services import google_binding, google_oauth

router = APIRouter(prefix="/sites/{site_id}/google", tags=["google"])
fixed_router = APIRouter(prefix="/sites", tags=["google"])


def _get_site_or_404(db: Session, site_id: uuid.UUID) -> Site:
    site = db.get(Site, site_id)
    if site is None:
        raise api_error("not_found", "Site not found", 404)
    return site


def _oauth_error_reason(exc: HTTPException) -> str:
    detail = exc.detail
    if isinstance(detail, dict):
        err = detail.get("error")
        if isinstance(err, dict) and err.get("code"):
            return str(err["code"])
    return "oauth_failed"


@fixed_router.get("/oauth-callback-fixed")
def oauth_callback_fixed(
    db: Session = Depends(get_db),
    code: str | None = Query(None),
    state: str | None = Query(None),
    error: str | None = Query(None),
) -> RedirectResponse:
    """Google browser redirect target — no JWT; site/user come from one-time state."""
    if error:
        return RedirectResponse(
            google_oauth.build_frontend_oauth_return_url(
                status="error", reason=error
            ),
            status_code=302,
        )
    if not code or not state:
        return RedirectResponse(
            google_oauth.build_frontend_oauth_return_url(
                status="error", reason="missing_params"
            ),
            status_code=302,
        )
    try:
        binding = google_oauth.complete_fixed_oauth_callback(
            db, code=code, state=state
        )
    except HTTPException as exc:
        return RedirectResponse(
            google_oauth.build_frontend_oauth_return_url(
                status="error", reason=_oauth_error_reason(exc)
            ),
            status_code=302,
        )
    return RedirectResponse(
        google_oauth.build_frontend_oauth_return_url(
            status="connected", site_id=binding.site_id
        ),
        status_code=302,
    )


@router.post("/oauth/start", response_model=OAuthStartResponse)
def oauth_start(
    site_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OAuthStartResponse:
    site = _get_site_or_404(db, site_id)
    settings = get_settings()
    state = google_oauth.create_oauth_state(
        db, site_id=site.id, user_id=current_user.id
    )
    return OAuthStartResponse(
        authorize_url=google_oauth.build_authorize_url(state=state, settings=settings)
    )


@router.get("/oauth/callback", response_model=GoogleBindingOut)
def oauth_callback(
    site_id: uuid.UUID,
    code: str = Query(...),
    state: str = Query(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> GoogleBindingOut:
    site = _get_site_or_404(db, site_id)
    binding = google_oauth.complete_oauth_callback(
        db,
        site=site,
        user=current_user,
        code=code,
        state=state,
    )
    return GoogleBindingOut.model_validate(binding)


@router.get("/binding", response_model=GoogleBindingOut)
def get_binding(
    site_id: uuid.UUID,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> GoogleBindingOut:
    _get_site_or_404(db, site_id)
    binding = db.scalar(
        select(SiteGoogleBinding)
        .where(
            SiteGoogleBinding.site_id == site_id,
            SiteGoogleBinding.valid_to.is_(None),
        )
        .order_by(SiteGoogleBinding.binding_version.desc())
        .limit(1)
    )
    if binding is None:
        raise api_error("not_found", "Google binding not found", 404)
    return GoogleBindingOut.model_validate(binding)


@router.get("/resources", response_model=GoogleResourcesOut)
def list_resources(
    site_id: uuid.UUID,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> GoogleResourcesOut:
    _get_site_or_404(db, site_id)
    return GoogleResourcesOut.model_validate(
        google_binding.list_google_resources(db, site_id=site_id)
    )


@router.put("/binding", response_model=GoogleBindingOut)
def put_binding(
    site_id: uuid.UUID,
    body: GoogleBindingUpdate,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> GoogleBindingOut:
    _get_site_or_404(db, site_id)
    binding = google_binding.update_google_binding(
        db,
        site_id=site_id,
        gsc_site_url=body.gsc_site_url,
        ga4_property_id=body.ga4_property_id,
    )
    return GoogleBindingOut.model_validate(binding)


@router.post("/disconnect", response_model=DisconnectResponse)
def disconnect(
    site_id: uuid.UUID,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DisconnectResponse:
    _get_site_or_404(db, site_id)
    return DisconnectResponse(**google_oauth.disconnect_google(db, site_id))


@router.post("/revoke", response_model=RevokeResponse)
def revoke(
    site_id: uuid.UUID,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RevokeResponse:
    _get_site_or_404(db, site_id)
    return RevokeResponse(**google_oauth.revoke_google(db, site_id))
