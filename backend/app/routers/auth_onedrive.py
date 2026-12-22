import secrets

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.models import OAuthToken
from app.onedrive_service import (
    build_onedrive_provider,
    pop_pkce_verifier,
    save_pkce_verifier,
    save_tokens,
)
from app.schemas import OneDriveStatusResponse

router = APIRouter(prefix="/auth/onedrive", tags=["onedrive-auth"])


@router.get("/login")
def onedrive_login() -> RedirectResponse:
    settings = get_settings()
    if not settings.onedrive_client_id:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="ONEDRIVE_CLIENT_ID is not configured.",
        )
    provider = build_onedrive_provider()
    pkce = provider.generate_pkce_pair()
    state = secrets.token_urlsafe(24)
    save_pkce_verifier(state, pkce.code_verifier)
    auth_url = provider.get_auth_url(code_challenge=pkce.code_challenge, state=state)
    return RedirectResponse(url=auth_url, status_code=status.HTTP_302_FOUND)


@router.get("/callback")
def onedrive_callback(
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
    error_description: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    if error:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"OneDrive OAuth error: {error} - {error_description or ''}".strip(),
        )
    if not code or not state:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing 'code' or 'state' query parameter.",
        )
    code_verifier = pop_pkce_verifier(state)
    if not code_verifier:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired OAuth state parameter.",
        )

    provider = build_onedrive_provider()
    tokens = provider.exchange_code(code=code, code_verifier=code_verifier)
    save_tokens(
        db=db,
        access_token=tokens.access_token,
        refresh_token=tokens.refresh_token,
        expires_in=tokens.expires_in,
    )

    frontend_url = get_settings().frontend_url.rstrip("/")
    return RedirectResponse(
        url=f"{frontend_url}/?onedrive=connected",
        status_code=status.HTTP_302_FOUND,
    )


@router.get("/status", response_model=OneDriveStatusResponse)
def onedrive_status(db: Session = Depends(get_db)) -> OneDriveStatusResponse:
    record = db.query(OAuthToken).filter(OAuthToken.provider == "onedrive").first()
    if record is None:
        return OneDriveStatusResponse(connected=False, expires_at=None)
    return OneDriveStatusResponse(connected=True, expires_at=record.expires_at)
