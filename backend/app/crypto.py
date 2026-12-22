from cryptography.fernet import Fernet, InvalidToken

from app.config import get_settings


def _get_fernet() -> Fernet:
    key = get_settings().token_encryption_key.strip()
    if not key:
        raise RuntimeError(
            "TOKEN_ENCRYPTION_KEY is missing. Generate one with: "
            "python -c \"from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())\""
        )
    try:
        return Fernet(key.encode("utf-8"))
    except Exception as exc:
        raise RuntimeError(
            "TOKEN_ENCRYPTION_KEY is invalid. It must be a 32-byte url-safe base64-encoded Fernet key."
        ) from exc


def encrypt_token(plaintext: str) -> str:
    return _get_fernet().encrypt(plaintext.encode("utf-8")).decode("utf-8")


def decrypt_token(ciphertext: str) -> str:
    try:
        return _get_fernet().decrypt(ciphertext.encode("utf-8")).decode("utf-8")
    except InvalidToken as exc:
        raise RuntimeError(
            "Failed to decrypt stored OAuth token. TOKEN_ENCRYPTION_KEY may have changed."
        ) from exc
