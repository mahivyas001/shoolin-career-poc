from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.config import get_settings
from app.crypto import decrypt_token, encrypt_token
from app.models import OAuthToken
from cloud_storage import OneDriveProvider, StorageAuthError, StorageProvider

# In-memory PKCE state -> code_verifier store for the spike
_pkce_state_store: dict[str, str] = {}


def save_pkce_verifier(state: str, code_verifier: str) -> None:
    _pkce_state_store[state] = code_verifier


def pop_pkce_verifier(state: str) -> str | None:
    return _pkce_state_store.pop(state, None)


def build_onedrive_provider(access_token: str | None = None) -> OneDriveProvider:
    settings = get_settings()
    return OneDriveProvider(
        client_id=settings.onedrive_client_id,
        redirect_uri=settings.onedrive_redirect_uri,
        tenant_id=settings.onedrive_tenant_id,
        client_secret=settings.onedrive_client_secret or None,
        access_token=access_token,
        max_file_size_bytes=settings.max_upload_mb * 1024 * 1024,
    )


def save_tokens(
    db: Session,
    access_token: str,
    refresh_token: str | None,
    expires_in: int,
) -> OAuthToken:
    expires_at = datetime.now(timezone.utc) + timedelta(seconds=expires_in)
    record = db.query(OAuthToken).filter(OAuthToken.provider == "onedrive").first()
    enc_access = encrypt_token(access_token)
    enc_refresh = encrypt_token(refresh_token) if refresh_token else None

    if record is None:
        record = OAuthToken(
            provider="onedrive",
            access_token_encrypted=enc_access,
            refresh_token_encrypted=enc_refresh,
            expires_at=expires_at,
        )
        db.add(record)
    else:
        record.access_token_encrypted = enc_access
        if enc_refresh is not None:
            record.refresh_token_encrypted = enc_refresh
        record.expires_at = expires_at

    db.commit()
    db.refresh(record)
    return record


def get_storage_provider(db: Session) -> StorageProvider:
    """Return an authenticated OneDriveProvider, refreshing the access token if needed."""
    record = db.query(OAuthToken).filter(OAuthToken.provider == "onedrive").first()
    if record is None:
        raise StorageAuthError("OneDrive is not connected. Please connect via /auth/onedrive/login.")

    now = datetime.now(timezone.utc)
    expires_at = record.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)

    if expires_at <= now + timedelta(seconds=60):
        if not record.refresh_token_encrypted:
            raise StorageAuthError("OneDrive token expired and no refresh token is available.")
        refresh_tok = decrypt_token(record.refresh_token_encrypted)
        provider = build_onedrive_provider()
        new_tokens = provider.refresh_access_token(refresh_tok)
        save_tokens(
            db,
            access_token=new_tokens.access_token,
            refresh_token=new_tokens.refresh_token,
            expires_in=new_tokens.expires_in,
        )
        return build_onedrive_provider(access_token=new_tokens.access_token)

    access_tok = decrypt_token(record.access_token_encrypted)
    return build_onedrive_provider(access_token=access_tok)
