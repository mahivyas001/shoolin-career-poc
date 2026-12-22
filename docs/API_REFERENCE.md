# API Reference

## 1. `storage-lib` (`cloud_storage` Python Package)

Framework-agnostic package (`pip install -e ./storage-lib`) with zero FastAPI or database dependencies.

### Custom Exceptions
- `StorageError`: Base exception for all `cloud_storage` errors.
- `InvalidFileError(StorageError)`: Raised when resume validation fails (empty, wrong extension, wrong MIME type, >10 MB, or invalid `.pdf`/`.doc`/`.docx` content).
- `StorageAuthError(StorageError)`: Raised when OAuth token exchange, refresh (`invalid_grant`), or Graph API authentication fails (`401`).
- `StorageNotFoundError(StorageError)`: Raised when a requested file does not exist (`404` on download/replace/delete/metadata).
- `StorageQuotaError(StorageError)`: Raised when storage quota is exhausted (`507` / `insufficientStorage`).
- `StorageRateLimitError(StorageError)`: Raised when rate-limited (`429`) after bounded `Retry-After` retries.
- `StorageNetworkError(StorageError)`: Raised on `httpx.TimeoutException` or `httpx.RequestError`.

### `StorageProvider` Interface (`cloud_storage.base`)
```python
class StorageProvider(ABC):
    def upload(self, file_bytes: bytes, original_name: str, content_type: str | None = None) -> UploadResult: ...
    def download_stream(self, provider_file_id: str, chunk_size: int = 65536) -> Iterator[bytes]: ...
    def replace(self, provider_file_id: str, file_bytes: bytes, original_name: str = "document.pdf", content_type: str | None = None) -> UploadResult: ...
    def delete(self, provider_file_id: str) -> None: ...
    def get_metadata(self, provider_file_id: str) -> FileMetadata: ...
    def list_files(self) -> list[FileMetadata]: ...
    def check_connection(self) -> bool: ...
```

### Implementations
- `OneDriveProvider(client_id, redirect_uri, tenant_id="common", client_secret=None, access_token=None, max_file_size_bytes=10*1024*1024)`
  - PKCE helpers: `generate_pkce_pair()`, `get_auth_url(code_challenge, state=None)`, `exchange_code(code, code_verifier)`, `refresh_access_token(refresh_token)`.
- `DropboxProvider`: Stub implementing `StorageProvider` (raises `NotImplementedError`).

### Standalone Usage Example
```python
from cloud_storage import OneDriveProvider, validate_pdf

pdf_bytes = b"%PDF-1.4\n%%EOF"
validate_pdf(pdf_bytes, "resume.pdf", content_type="application/pdf")

provider = OneDriveProvider(
    client_id="your-client-id",
    redirect_uri="http://localhost:8000/auth/onedrive/callback",
    access_token="your-access-token",
)
result = provider.upload(pdf_bytes, "resume.pdf", content_type="application/pdf")
```

---

## 2. FastAPI Backend Endpoints

All `/files` endpoints require `X-User-Id` and `X-User-Role` (`candidate`, `recruiter_admin`, or `admin`) headers.

### OneDrive OAuth Endpoints
| Method | Path | Description | Responses |
| --- | --- | --- | --- |
| `GET` | `/auth/onedrive/login` | Generates PKCE challenge + `state` and redirects to Microsoft Entra ID. | `302` Redirect, `500` if unconfigured |
| `GET` | `/auth/onedrive/callback` | Validates `state`, exchanges code for tokens, encrypts with Fernet, stores in Postgres, redirects to `FRONTEND_URL/?onedrive=connected`. | `302` Redirect, `400` invalid state/error |
| `GET` | `/auth/onedrive/status` | Returns OneDrive connection status and token expiry timestamp. | `200` `{"connected": bool, "expires_at": datetime \| null}` |

### Candidate Registration Endpoints
| Method | Path | Allowed Roles | Description | Responses |
| --- | --- | --- | --- | --- |
| `POST` | `/candidates` | `candidate`, `admin` | Multipart (`name`, `email`, `contact_number`, optional `additional_info`, `resume`). Supports `Idempotency-Key` header. | `201` `CandidateResponse`, `400` invalid file, `403` `recruiter_admin` |
| `GET` | `/candidates` | `candidate` (own), `recruiter_admin` (all), `admin` (all) | Lists registered candidates with latest file metadata. | `200` `list[CandidateResponse]` |

### File Management & Provider Endpoints
| Method | Path | Allowed Roles | Description | Responses |
| --- | --- | --- | --- | --- |
| `POST` | `/files/upload` | `candidate`, `admin` | Validates `.pdf`/`.doc`/`.docx` (<=10 MB) & uploads to OneDrive (simple PUT <=4 MB, `createUploadSession` >4 MB). Supports `Idempotency-Key`. | `201` `FileResponse`, `400` invalid file, `401` auth, `403` `recruiter_admin` |
| `GET` | `/files` | `candidate`, `recruiter_admin`, `admin` | Lists files (`?include_deleted=true` honored for `admin` only). | `200` `list[FileResponse]`, `401` missing headers |
| `GET` | `/files/{file_id}/download` | `candidate` (own), `recruiter_admin` (active), `admin` (all) | Proxied `StreamingResponse`. | `200` stream, `403` forbidden, `404` not found |
| `PUT` | `/files/{file_id}` | `candidate` (own active), `recruiter_admin` (active), `admin` (all) | Overwrites file content in OneDrive & updates metadata. | `200` `FileResponse`, `400` invalid file, `403` forbidden, `404` not found |
| `DELETE` | `/files/{file_id}` | `candidate` (own active), `recruiter_admin` (active), `admin` (all) | Soft deletes in Postgres (`is_deleted=True`, `file_status="deleted"`). | `200` `FileResponse`, `403` forbidden, `404` not found |
| `DELETE` | `/files/{file_id}/permanent` | `admin` | Permanently deletes from OneDrive and removes Postgres row. | `200` `{"detail": "File permanently deleted."}`, `403` non-admin, `404` not found |
| `GET` | `/files/provider/check` | `candidate`, `recruiter_admin`, `admin` | Calls `provider.check_connection()`. | `200` `{"connected": true}` |
| `GET` | `/files/provider/list` | `admin` | Calls `provider.list_files()` on OneDrive `approot`. | `200` `list[ProviderFileMetadataResponse]`, `403` non-admin |
| `GET` | `/files/{file_id}/provider-metadata` | `candidate` (own), `recruiter_admin` (active), `admin` (all) | Calls `provider.get_metadata()`. | `200` `ProviderFileMetadataResponse`, `404` not found |
