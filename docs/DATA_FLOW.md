# Data Flow & Architecture Diagrams

## 1. OAuth 2.0 + PKCE Handshake & Encrypted Token Persistence

```mermaid
sequenceDiagram
    actor User
    participant FE as Frontend (React)
    participant BE as Backend (FastAPI)
    participant MS as Microsoft Entra ID
    participant DB as PostgreSQL (oauth_tokens)

    User->>FE: Click "Connect OneDrive"
    FE->>BE: GET /auth/onedrive/login
    BE->>BE: Generate PKCE (verifier, S256 challenge) & state
    BE-->>FE: 302 Redirect to login.microsoftonline.com
    User->>MS: Sign in & grant Files.ReadWrite.AppFolder
    MS-->>BE: GET /auth/onedrive/callback?code=...&state=...
    BE->>BE: Validate state & pop code_verifier
    BE->>MS: POST /token (code + code_verifier)
    MS-->>BE: access_token + refresh_token + expires_in
    BE->>BE: Encrypt tokens with Fernet (TOKEN_ENCRYPTION_KEY)
    BE->>DB: Upsert encrypted tokens in oauth_tokens
    BE-->>FE: 302 Redirect to FRONTEND_URL/?onedrive=connected
```

---

## 2. Candidate Registration & Resume Upload (`.pdf`/`.doc`/`.docx`, `<= 10 MB`, Idempotency & Rollback)

```mermaid
sequenceDiagram
    actor User
    participant FE as Frontend (React)
    participant BE as Backend (FastAPI)
    participant LIB as storage-lib (OneDriveProvider)
    participant MS as Microsoft Graph API
    participant DB as PostgreSQL (candidates, files)

    User->>FE: Submit Candidate Form + Resume
    FE->>BE: POST /candidates (X-User-Id, X-User-Role, Idempotency-Key)
    BE->>BE: RBAC check (candidate or admin)
    BE->>DB: Check Idempotency-Key BEFORE OneDrive upload
    alt Already processed
        DB-->>BE: Existing Candidate + FileRecord
        BE-->>FE: 201 Created (deduplicated)
    else New request
        BE->>LIB: provider.upload(file_bytes, original_name, content_type)
        LIB->>LIB: validate_resume() (.pdf/.doc/.docx, <=10MB, magic/ZIP)
        LIB->>LIB: Generate UUID storage_filename
        alt Size <= 4 MB
            LIB->>MS: PUT /me/drive/special/approot:/{uuid}.{ext}:/content
        else Size > 4 MB
            LIB->>MS: POST .../createUploadSession + 320 KiB-aligned PUT chunks
        end
        MS-->>LIB: 201 Created (provider_file_id, size)
        LIB-->>BE: UploadResult (mime_type, storage_path)
        BE->>DB: Insert Candidate + FileRecord
        alt DB commit fails
            BE->>LIB: Compensating provider.delete(provider_file_id)
            BE-->>FE: 500 Error (no orphan in OneDrive)
        else DB commit succeeds
            BE-->>FE: 201 Created (CandidateResponse)
        end
    end
```

---

## 3. RBAC-Checked Backend-Proxied Download Stream

```mermaid
sequenceDiagram
    actor User
    participant FE as Frontend (React)
    participant BE as Backend (FastAPI)
    participant LIB as storage-lib (OneDriveProvider)
    participant MS as Microsoft Graph API

    User->>FE: Click Download
    FE->>BE: GET /files/{file_id}/download (X-User-Id, X-User-Role)
    BE->>BE: Load FileRecord & enforce RBAC (_assert_can_read)
    BE->>LIB: provider.download_stream(provider_file_id)
    LIB->>MS: GET /me/drive/items/{provider_file_id}/content (stream)
    MS-->>LIB: Byte chunks
    LIB-->>BE: Iterator[bytes]
    BE-->>FE: StreamingResponse (application/pdf, Content-Disposition)
    FE->>User: Trigger browser Blob download
```

---

## 4. Soft Delete vs. Admin Permanent Delete

```mermaid
sequenceDiagram
    actor User
    participant BE as Backend (FastAPI)
    participant DB as PostgreSQL (files)
    participant LIB as storage-lib (OneDriveProvider)
    participant MS as Microsoft Graph API

    alt Soft Delete (candidate own / recruiter_admin active / admin any)
        User->>BE: DELETE /files/{file_id}
        BE->>BE: Enforce RBAC (_assert_can_modify)
        BE->>DB: Set is_deleted=True, deleted_at=now()
        BE-->>User: 200 OK (file remains in OneDrive)
    else Permanent Delete (admin only)
        User->>BE: DELETE /files/{file_id}/permanent
        BE->>BE: Enforce admin role (403 otherwise)
        BE->>LIB: provider.delete(provider_file_id)
        LIB->>MS: DELETE /me/drive/items/{provider_file_id}
        BE->>DB: DELETE FROM files WHERE id = file_id
        BE-->>User: 200 OK
    end
```
