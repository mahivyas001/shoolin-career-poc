# OneDrive Cloud File Storage PoC

A lean, modular Proof of Concept for a secure, reusable Cloud File Storage system using **Microsoft OneDrive** (via Microsoft Graph API) as the storage backend.

## Architecture

```mermaid
flowchart LR
    FE["frontend/ (React + Vite)"] -->|"X-User-Id, X-User-Role"| BE["backend/ (FastAPI + RBAC + Fernet)"]
    BE -->|Metadata & Encrypted Tokens| PG["PostgreSQL (files, oauth_tokens)"]
    BE -->|Consumes| LIB["storage-lib/ (StorageProvider ABC)"]
    DEMO["reusability-demo/demo.py"] -->|Imports Directly| LIB
    LIB --> OD["OneDriveProvider"]
    LIB --> DBX["DropboxProvider (Stub)"]
    OD -->|OAuth2 PKCE + Graph API| MS["Microsoft Graph (AppFolder)"]
```

## RBAC Permissions Matrix

| Action | `candidate` | `recruiter_admin` | `admin` |
| --- | --- | --- | --- |
| Upload PDF | Own files only | Forbidden (`403`) | Allowed |
| List active files | Own files only | All active files | All active files |
| View soft-deleted files | Hidden | Hidden | Allowed (`?include_deleted=true`) |
| Download (proxied stream) | Own active files | All active files | All files |
| Replace PDF | Own active files | All active files | All files |
| Soft delete | Own active files | All active files | All files |
| Permanent delete | Forbidden (`403`) | Forbidden (`403`) | Allowed (OneDrive + Postgres) |

---

## Setup & Run (Windows / PowerShell)

### 1. Microsoft Entra App Registration
1. Open [Microsoft Entra Admin Center](https://entra.microsoft.com/) -> **App registrations** -> **New registration**.
2. Set **Supported account types** to **Accounts in any organizational directory and personal Microsoft accounts** (`common` tenant).
3. Add a **Web** Redirect URI: `http://localhost:8000/auth/onedrive/callback`.
4. Under **API permissions** -> **Microsoft Graph** -> **Delegated permissions**, add:
   - `Files.ReadWrite.AppFolder`
   - `offline_access`
5. Copy the **Application (client) ID** (and optionally create a **Client secret** if using a Web redirect URI).

### 2. Install `storage-lib` & Backend Dependencies
```powershell
pip install -r backend/requirements.txt
# Or for local editable development with a sibling storage-lib checkout:
# pip install -e ../storage-lib[dev]
```

### 3. Configure `backend/.env`
Copy `backend/.env.example` to `backend/.env` and fill in your Entra credentials. Generate a Fernet key for `TOKEN_ENCRYPTION_KEY`:
```powershell
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

### 4. Start PostgreSQL
```powershell
docker compose up -d
```

### 5. Start FastAPI Backend
```powershell
$env:PYTHONPATH="backend"
python -m uvicorn app.main:app --reload --port 8000
```

### 6. Start React Frontend
```powershell
cd frontend
npm install
npm run dev
```
Open `http://localhost:5173`, click **Connect OneDrive**, and test uploads, downloads, replacements, soft deletes, and role switching.

---

## Tests & Reusability Demo

Run unit and RBAC tests:
```powershell
# In the separate storage-lib repo:
# python -m pytest tests -v

# In this repo:
$env:PYTHONPATH="backend"; python -m pytest backend/tests -v
```

Run the standalone reusability demo (no FastAPI or database required):
```powershell
python reusability-demo/demo.py
```

---

## Documentation

- [Feasibility Report](docs/FEASIBILITY_REPORT.md) — OneDrive vs. Dropbox vs. AWS S3 comparison & recommendation
- [Data Flow & Sequence Diagrams](docs/DATA_FLOW.md) — OAuth PKCE, PDF upload, proxied download, and soft/permanent delete
- [API Reference](docs/API_REFERENCE.md) — `storage-lib` Python interface & FastAPI endpoints
- [Test Results](docs/TEST_RESULTS.md) — Automated test results & live verification checklist

## Production Handoff Notes

Before moving this spike to production:
1. **Real Authentication:** Replace `X-User-Id` and `X-User-Role` headers with verified JWT / OIDC tokens (e.g., Entra ID or Auth0).
2. **Secrets Management:** Store `TOKEN_ENCRYPTION_KEY` and `ONEDRIVE_CLIENT_SECRET` in a managed secrets vault (Azure Key Vault, AWS KMS/Secrets Manager) instead of `.env` files.
3. **Multi-Worker PKCE State:** Move the in-memory `_pkce_state_store` in `backend/app/onedrive_service.py` to Redis or PostgreSQL so OAuth callbacks work across multiple Uvicorn workers.
4. **Large File Uploads (>4 MB):** Implement Microsoft Graph resumable upload sessions (`createUploadSession`) in `OneDriveProvider` for PDFs larger than 4 MB.
5. **Additional Providers:** Implement `DropboxProvider` (currently a stub in `storage-lib/`) or an S3 adapter behind the same `StorageProvider` interface.
