"""Standalone demo proving `cloud_storage` works without FastAPI or a database."""

from __future__ import annotations

import os
from pathlib import Path

from cloud_storage import InvalidFileError, OneDriveProvider, validate_pdf


def _load_dotenv_if_present() -> None:
    env_path = Path(__file__).resolve().parent / ".env"
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


def run_local_validation_demo() -> bytes:
    print("=== 1. Local PDF Validation Demo (no credentials required) ===")
    valid_pdf = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF"
    validate_pdf(valid_pdf, "candidate_resume.pdf", content_type="application/pdf")
    print("[PASS] Valid PDF passed validation.")

    spoofed_pdf = b"Plain text disguised as a PDF"
    try:
        validate_pdf(spoofed_pdf, "fake.pdf", content_type="application/pdf")
    except InvalidFileError as exc:
        print(f"[PASS] Spoofed .pdf rejected as expected: {exc}")

    return valid_pdf


def run_live_onedrive_demo(valid_pdf: bytes) -> None:
    print("\n=== 2. Optional Live OneDrive Round-Trip ===")
    client_id = os.getenv("ONEDRIVE_CLIENT_ID", "").strip()
    access_token = os.getenv("ONEDRIVE_ACCESS_TOKEN", "").strip()
    redirect_uri = os.getenv("ONEDRIVE_REDIRECT_URI", "http://localhost:8000/auth/onedrive/callback")
    tenant_id = os.getenv("ONEDRIVE_TENANT_ID", "common")

    if not client_id or not access_token:
        print(
            "[SKIP] ONEDRIVE_CLIENT_ID or ONEDRIVE_ACCESS_TOKEN not set.\n"
            "       To run live mode, copy reusability-demo/.env.example to reusability-demo/.env\n"
            "       and set ONEDRIVE_CLIENT_ID and ONEDRIVE_ACCESS_TOKEN."
        )
        return

    provider = OneDriveProvider(
        client_id=client_id,
        redirect_uri=redirect_uri,
        tenant_id=tenant_id,
        access_token=access_token,
    )

    uploaded = provider.upload(valid_pdf, "demo_resume.pdf", content_type="application/pdf")
    print(f"[OK] Uploaded -> id={uploaded.provider_file_id}, storage_name={uploaded.storage_filename}")

    downloaded = b"".join(provider.download_stream(uploaded.provider_file_id))
    assert downloaded == valid_pdf
    print(f"[OK] Downloaded {len(downloaded)} bytes (matches original).")

    updated_pdf = b"%PDF-1.4\n%updated\n%%EOF"
    replaced = provider.replace(uploaded.provider_file_id, updated_pdf, "demo_resume_v2.pdf")
    print(f"[OK] Replaced -> id={replaced.provider_file_id}, size={replaced.size_bytes} bytes")

    provider.delete(uploaded.provider_file_id)
    print(f"[OK] Deleted -> id={uploaded.provider_file_id}")


if __name__ == "__main__":
    _load_dotenv_if_present()
    pdf_bytes = run_local_validation_demo()
    run_live_onedrive_demo(pdf_bytes)
