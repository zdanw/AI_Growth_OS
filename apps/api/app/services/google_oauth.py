"""Google OAuth: fixed redirect, atomic GETDEL state, user+site binding."""

from __future__ import annotations

import secrets
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import httpx
from fastapi import HTTPException
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.api.errors import api_error
from app.config import Settings, get_settings
from app.models import GoogleCredential, OAuthState, Site, SiteGoogleBinding, User
from app.security.token_crypto import encrypt_secret

OAUTH_SCOPES = (
    "https://www.googleapis.com/auth/webmasters.readonly",
    "https://www.googleapis.com/auth/analytics.readonly",
)

AUTHORIZE_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
REVOKE_ENDPOINT = "https://oauth2.googleapis.com/revoke"

STATE_TTL = timedelta(minutes=10)


def _require_google_settings(settings: Settings) -> None:
    if not settings.google_client_id or not settings.google_client_secret:
        raise api_error(
            "validation_error",
            "Google OAuth client is not configured",
            422,
        )
    if not settings.google_oauth_redirect_uri:
        raise api_error(
            "validation_error",
            "GOOGLE_OAUTH_REDIRECT_URI must be configured",
            422,
        )


def build_authorize_url(*, state: str, settings: Settings | None = None) -> str:
    settings = settings or get_settings()
    _require_google_settings(settings)
    query = urlencode(
        {
            "client_id": settings.google_client_id,
            "redirect_uri": settings.google_oauth_redirect_uri,
            "response_type": "code",
            "scope": " ".join(OAUTH_SCOPES),
            "state": state,
            "access_type": "offline",
            "include_granted_scopes": "true",
            "prompt": "consent",
        }
    )
    return f"{AUTHORIZE_ENDPOINT}?{query}"


def create_oauth_state(
    db: Session,
    *,
    site_id: uuid.UUID,
    user_id: uuid.UUID,
) -> str:
    state = secrets.token_urlsafe(32)
    db.add(
        OAuthState(
            state=state,
            site_id=site_id,
            user_id=user_id,
            expires_at=datetime.now(timezone.utc) + STATE_TTL,
        )
    )
    db.commit()
    return state


def exchange_code_for_tokens(*, code: str, redirect_uri: str) -> dict:
    settings = get_settings()
    _require_google_settings(settings)
    with httpx.Client(timeout=30.0) as client:
        response = client.post(
            TOKEN_ENDPOINT,
            data={
                "code": code,
                "client_id": settings.google_client_id,
                "client_secret": settings.google_client_secret,
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
            },
        )
    if response.status_code >= 400:
        raise api_error("validation_error", "Google token exchange failed", 400)
    return response.json()


def revoke_google_token(token: str) -> None:
    with httpx.Client(timeout=30.0) as client:
        response = client.post(REVOKE_ENDPOINT, data={"token": token})
    if response.status_code >= 400:
        raise RuntimeError(f"Google revoke failed: HTTP {response.status_code}")


def getdel_oauth_state(db: Session, state: str) -> OAuthState | None:
    """Atomically consume one-time state (Postgres DELETE … RETURNING)."""
    row = db.execute(
        delete(OAuthState).where(OAuthState.state == state).returning(OAuthState)
    ).scalars().first()
    return row


def _current_binding(db: Session, site_id: uuid.UUID) -> SiteGoogleBinding | None:
    return db.scalar(
        select(SiteGoogleBinding)
        .where(
            SiteGoogleBinding.site_id == site_id,
            SiteGoogleBinding.valid_to.is_(None),
        )
        .order_by(SiteGoogleBinding.binding_version.desc())
        .limit(1)
    )


def _ensure_initial_binding(db: Session, site_id: uuid.UUID) -> SiteGoogleBinding:
    existing = _current_binding(db, site_id)
    if existing is not None:
        return existing
    binding = SiteGoogleBinding(site_id=site_id, binding_version=1)
    db.add(binding)
    db.flush()
    return binding


def _upsert_credentials(
    db: Session,
    *,
    site_id: uuid.UUID,
    token_payload: dict,
    encrypt_key: str,
) -> GoogleCredential:
    access_token = token_payload.get("access_token")
    if not access_token:
        raise api_error("validation_error", "Google response missing access_token", 400)

    refresh_token = token_payload.get("refresh_token")
    expires_in = token_payload.get("expires_in")
    scope_raw = token_payload.get("scope") or " ".join(OAUTH_SCOPES)
    scopes = [s for s in str(scope_raw).split() if s]

    expiry: datetime | None = None
    if expires_in is not None:
        expiry = datetime.now(timezone.utc) + timedelta(seconds=int(expires_in))

    cred = db.scalar(
        select(GoogleCredential).where(GoogleCredential.site_id == site_id)
    )
    if cred is None:
        cred = GoogleCredential(site_id=site_id)
        db.add(cred)

    # No new refresh → do not overwrite an existing refresh token.
    if refresh_token:
        cred.encrypted_refresh_token = encrypt_secret(refresh_token, encrypt_key)
    elif cred.encrypted_refresh_token is None:
        raise api_error(
            "validation_error",
            "Google response missing refresh_token and no existing refresh stored",
            400,
        )

    cred.encrypted_access_token = encrypt_secret(access_token, encrypt_key)
    cred.token_expiry = expiry
    cred.scopes = scopes
    cred.updated_at = datetime.now(timezone.utc)
    db.flush()
    return cred


def complete_oauth_callback(
    db: Session,
    *,
    site: Site,
    user: User,
    code: str,
    state: str,
) -> SiteGoogleBinding:
    settings = get_settings()
    _require_google_settings(settings)

    # Consume state first (GETDEL). Never leave reusable state after this point.
    consumed = getdel_oauth_state(db, state)
    if consumed is None:
        db.rollback()
        raise api_error("oauth_state_invalid", "OAuth state is invalid or reused", 400)

    invalid = False
    if consumed.site_id != site.id or consumed.user_id != user.id:
        invalid = True
    else:
        expires_at = consumed.expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        if expires_at < datetime.now(timezone.utc):
            invalid = True

    if invalid:
        db.commit()
        raise api_error("oauth_state_invalid", "OAuth state is invalid or reused", 400)

    # Persist consume before external exchange so failures cannot revive state.
    db.commit()

    try:
        token_payload = exchange_code_for_tokens(
            code=code,
            redirect_uri=settings.google_oauth_redirect_uri,
        )
    except Exception as exc:
        # State already consumed — client must restart OAuth; do not restore state.
        if isinstance(exc, HTTPException):
            raise
        raise api_error(
            "validation_error",
            "Google token exchange failed; restart OAuth",
            400,
        ) from exc

    _upsert_credentials(
        db,
        site_id=site.id,
        token_payload=token_payload,
        encrypt_key=settings.credential_encrypt_key,
    )
    binding = _ensure_initial_binding(db, site.id)
    db.commit()
    db.refresh(binding)
    return binding


def clear_local_tokens(db: Session, site_id: uuid.UUID) -> GoogleCredential | None:
    cred = db.scalar(
        select(GoogleCredential).where(GoogleCredential.site_id == site_id)
    )
    if cred is None:
        return None
    cred.encrypted_refresh_token = None
    cred.encrypted_access_token = None
    cred.token_expiry = None
    cred.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(cred)
    return cred


def disconnect_google(db: Session, site_id: uuid.UUID) -> dict:
    clear_local_tokens(db, site_id)
    return {"status": "disconnected"}


def revoke_google(db: Session, site_id: uuid.UUID) -> dict:
    settings = get_settings()
    cred = db.scalar(
        select(GoogleCredential).where(GoogleCredential.site_id == site_id)
    )
    revoke_status = "skipped"
    if cred is not None:
        token = cred.encrypted_refresh_token or cred.encrypted_access_token
        if token:
            from app.security.token_crypto import decrypt_secret

            try:
                plaintext = decrypt_secret(token, settings.credential_encrypt_key)
                revoke_google_token(plaintext)
                revoke_status = "succeeded"
            except Exception:
                revoke_status = "failed"
        # Even if revoke fails, never restore local tokens.
        cred.encrypted_refresh_token = None
        cred.encrypted_access_token = None
        cred.token_expiry = None
        cred.updated_at = datetime.now(timezone.utc)
        db.commit()
    return {"status": "disconnected", "revoke_status": revoke_status}
