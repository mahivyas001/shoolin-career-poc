# Functional & Security Test Results

## 1. Automated Test Suite

| Suite | Command | Result | Notes |
| --- | --- | --- | --- |
| `storage-lib` Unit Tests | `python -m pytest storage-lib/tests -v` | **11 passed** (`0.83s`) | `.pdf`/`.doc`/`.docx` validation, zip-bomb entry cap, 10 MB limit, mocked `createUploadSession` (>4 MB), `get_metadata`, `list_files`, `check_connection`, `429`/`507`/`httpx` error mapping. |
| `backend` RBAC & Resilience Tests | `python -m pytest backend/tests -v` | **5 passed** (`2.99s`) | In-memory SQLite + `InMemoryStorageProvider`. Covers `candidate` isolation, `recruiter_admin` active-only modify, `admin` permanent delete, `Idempotency-Key` dedup, and compensating `provider.delete` on DB failure. |
| `reusability-demo` (Local) | `python reusability-demo/demo.py` | **2 passed, 1 skipped** | Local valid PDF & spoofed `.pdf` rejection passed without FastAPI/DB. |
| `frontend` Production Build | `cd frontend && npm run build` | **Passed** (`1.42s`) | Vite production bundle built with zero errors. |

---

## 2. Live API Verification (`2026-12-22T22:34+05:30`)

Executed via [`scripts/benchmark.py`](../scripts/benchmark.py) against live PostgreSQL + personal OneDrive (`approot`), with all 13 test files permanently deleted afterward:

| Check | Result | Observed Output |
| --- | --- | --- |
| Unauthenticated `GET /files` | `[PASS]` | HTTP `401` |
| `POST /candidates` (`.pdf`, `.doc`, `.docx`) | `[PASS]` | HTTP `201` for all 3 formats |
| Spoofed `.docx` (plain ZIP), fake `.pdf`, `>10 MB` | `[PASS]` | HTTP `400` for all 3 |
| Resumable `5 MB` upload + download SHA-256 | `[PASS]` | HTTP `201` upload, `200` download, SHA-256 match (`5,242,889` bytes) |
| Identical `resume.pdf` filenames | `[PASS]` | Distinct `provider_file_id` and UUID `storage_filename` |
| `Idempotency-Key` replay on `POST /candidates` | `[PASS]` | Single candidate + file record returned |
| `provider/check`, `provider-metadata`, `provider/list` | `[PASS]` | HTTP `200` |
| Automatic expired-token refresh (`2026-12-21T16:07+05:30`) | `[PASS]` | Proactive `expires_at` refresh (`access_token_changed: true`, `refresh_token_changed: true`) |
| Live `reusability-demo/demo.py` (`2026-12-21T16:08+05:30`) | `[PASS]` | `returncode: 0` (`upload` -> `download_stream` -> `replace` -> `delete`) |

---

## 3. Benchmarks (`2026-12-22T22:34+05:30`)

| Payload | Upload | Download |
| --- | --- | --- |
| `100 KB` PDF | `1.33s` (`0.07 MB/s`) | `1.89s` (`0.05 MB/s`) |
| `1 MB` PDF | `2.60s` (`0.39 MB/s`) | `2.17s` (`0.46 MB/s`) |
| `5 MB` PDF (`createUploadSession`) | `3.77s` (`1.33 MB/s`) | `2.54s` (`1.97 MB/s`) |
| `3 × 500 KB` Concurrent | `6.46s` wall (`[2.53s, 3.98s, 6.43s]`), `3/3` HTTP `201` | — |

---

## 4. Acceptance Criteria (`AC01`–`AC17`) Matrix

| AC | Requirement | Status | Evidence |
| --- | --- | --- | --- |
| `AC01` | Candidate registration form + resume upload | `[PASS]` | `POST /candidates` live `201` + manually verified in browser on `http://localhost:5173` (`2026-12-22`) |
| `AC02` | `.pdf`, `.doc`, `.docx` validation (ext, MIME, magic/ZIP) | `[PASS]` | `test_validation.py` + live `POST /candidates` |
| `AC03` | Reject spoofed/invalid files (`400`) | `[PASS]` | `test_validation.py` + live `400` checks |
| `AC04` | Max upload size 10 MB | `[PASS]` | `test_oversized_10mb_fails` + live `400` |
| `AC05` | Resumable upload >4 MB (`createUploadSession`) | `[PASS]` | `test_onedrive.py` + live 5 MB SHA-256 match |
| `AC06` | UUID-based stored filenames | `[PASS]` | `OneDriveProvider.upload` + live `AC11` check |
| `AC07` | Encrypted OAuth tokens at rest (Fernet) | `[PASS]` | `backend/app/crypto.py` + `oauth_tokens` |
| `AC08` | Automatic token refresh | `[PASS]` | Proactive `expires_at` refresh verified live |
| `AC09` | Backend-proxied download streaming | `[PASS]` | `GET /files/{id}/download` (`StreamingResponse`) |
| `AC10` | 3-role RBAC (`candidate`, `recruiter_admin`, `admin`) | `[PASS]` | `test_rbac.py` (5 passed) |
| `AC11` | Identical original filenames don't overwrite | `[PASS]` | Live `resume.pdf` x2 distinct IDs |
| `AC12` | Compensating delete on DB failure | `[PASS]` | `test_compensating_delete_when_db_commit_fails` |
| `AC13` | `Idempotency-Key` duplicate protection | `[PASS]` | `test_rbac.py` + live `POST /candidates` replay |
| `AC14` | `StorageProvider` ABC + 7 methods | `[PASS]` | `base.py` + `OneDriveProvider` + `DropboxProvider` |
| `AC15` | Provider swappable without editing routes | `[PASS]` | `get_provider` dependency injection |
| `AC16` | Configured via env/config | `[PASS]` | `backend/app/config.py` + `.env.example` |
| `AC17` | Standalone `reusability-demo` without FastAPI | `[PASS]` | `reusability-demo/demo.py` |

---

## 5. Browser UI Manual Verification (`2026-12-22`, `http://localhost:5173`)

- `[PASS]` **Candidate Registration Form (`2026-12-22`):** Submitted candidate with valid `.pdf`/`.docx` on `http://localhost:5173`; row appeared with `mime_type` and `active` badge.
- `[PASS]` **Spoofed File Rejection (`2026-12-22`):** Uploaded spoofed `.pdf` / `.txt` via Quick Upload dropzone; UI displayed `400` error banner cleanly without breaking the page.
- `[PASS]` **Role Isolation (`2026-12-22`):** Switched to `Candidate 2` and confirmed `Candidate 1`'s file was not visible.
- `[PASS]` **Replace, Soft Delete & Permanent Delete (`2026-12-22`):** Switched to `Recruiter Admin` to replace and soft-delete, then switched to `Admin`, enabled `Include Soft-Deleted`, and permanently deleted from Postgres and OneDrive.
