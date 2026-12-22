# Cloud File Storage Feasibility Report

**Project:** Shoolin Career — Secure Cloud File Storage PoC  
**Evaluated Backends:** Microsoft OneDrive (Graph API) vs. Dropbox vs. AWS S3

---

## Executive Summary

- **Microsoft OneDrive (Graph API):** Acceptable for a **low-traffic or internal PoC** where user-delegated Microsoft accounts already exist and zero cloud infrastructure provisioning is desired.
- **AWS S3:** **Recommended for production scale.** Purpose-built object storage with IAM/KMS integration, presigned URLs, native object versioning, virtually unlimited throughput, and predictable per-GB pricing.

---

## Comparison Matrix

| Dimension | Microsoft OneDrive (Graph API) | Dropbox (API v2) | AWS S3 |
| --- | --- | --- | --- |
| **Auth Model** | Delegated OAuth 2.0 + PKCE (`Files.ReadWrite.AppFolder`, `offline_access`). Requires user consent & refresh token lifecycle. | Delegated OAuth 2.0 + PKCE (`files.content.write`). Requires user consent & refresh token lifecycle. | **IAM Roles / Instance Profiles / Access Keys** (machine-to-machine, no human OAuth consent). |
| **Download Delivery** | Backend-proxied streaming (recommended to hide Graph URLs/tokens) or short-lived `@microsoft.graph.downloadUrl`. | Backend-proxied streaming or temporary link (`/files/get_temporary_link`). | **Presigned GET/PUT URLs** (offloads bandwidth from API servers) or backend-proxied streaming. |
| **Native Versioning** | Built-in file version history on OneDrive items. | Built-in file version history (retention depends on plan). | **S3 Bucket Versioning** (immutable version IDs, lifecycle rules). |
| **File Size Limits** | **4 MB** simple `PUT`; resumable upload session (`createUploadSession`) required for >4 MB. | **150 MB** simple upload; upload session required for larger files. | **5 GB** single `PUT`; multipart upload up to **5 TB**. |
| **Rate Limits / Quotas** | Per-user/app Graph throttling (`429 Too Many Requests`), personal storage quotas (5 GB free / 1 TB M365). | Per-app/user API rate limits, account storage quotas. | **3,500 PUT / 5,500 GET req/s per prefix**, virtually unlimited storage. |
| **Security & Compliance** | Tied to a user's Microsoft account; tokens must be encrypted at rest (Fernet/KMS). | Tied to a user's Dropbox account; tokens must be encrypted at rest. | **SSE-KMS encryption at rest**, bucket policies, VPC endpoints, CloudTrail audit logs, SOC2/HIPAA/GDPR ready. |
| **Maintenance Overhead** | Medium-high: token expiry/refresh, personal vs. Business OneDrive quirks (`approot` resolution). | Medium: OAuth token lifecycle & quota management. | **Low:** standard SDK (`boto3`), no OAuth refresh tokens to manage. |

---

## Observed Benchmarks (Personal OneDrive, `2026-12-22`)

Measured via [`scripts/benchmark.py`](../scripts/benchmark.py) against live Microsoft Graph (`approot`) with backend-proxied streaming:

| Payload | Upload Time | Upload Throughput | Download Time | Download Throughput |
| --- | --- | --- | --- | --- |
| `100 KB` PDF | `1.33s` | `0.07 MB/s` | `1.89s` | `0.05 MB/s` |
| `1 MB` PDF | `2.60s` | `0.39 MB/s` | `2.17s` | `0.46 MB/s` |
| `5 MB` PDF (`createUploadSession`) | `3.77s` | `1.33 MB/s` | `2.54s` | `1.97 MB/s` |
| `3 × 500 KB` Concurrent | `6.46s` wall (`[2.53s, 3.98s, 6.43s]`) | `3/3` HTTP `201` (0 × `429`) | — | — |

---

## Security, Risk & Operational Considerations

1. **Malware Scanning (Pre-Production Requirement):**
   - Current PoC validates extension, MIME type, magic bytes (`%PDF-`, OLE2, DOCX ZIP structure + zip-bomb caps), but does not scan for embedded malware/macros.
   - **Production approach:** Stream uploads to a quarantine prefix/bucket, run an async worker with **ClamAV** or **Microsoft Defender for Storage**, and promote to `active` only after a clean scan.
2. **Account Ownership & Dependency Risk:**
   - Personal OneDrive (`common` tenant) ties app storage to an individual user's account and 5 GB quota; if that user leaves or revokes consent (`invalid_grant`), all uploads fail until re-authenticated.
   - **Mitigation:** Use an org-owned service account or migrate to **AWS S3** with IAM roles.
3. **Technical Limitations vs. AWS S3:**
   - Delegated OAuth tokens require refresh lifecycle management; reactive `401` retry on mid-request token revocation is not implemented (only proactive `expires_at <= now + 60s` refresh).
   - PoC uses simulated `X-User-Id` / `X-User-Role` headers instead of verified JWT/OIDC tokens.
4. **Backup & Recovery Strategy:**
   - PostgreSQL metadata (`files`, `candidates`) should have automated daily `pg_dump` / WAL archiving.
   - Soft-deleted files remain in OneDrive until admin permanent delete; production S3 should enable **Bucket Versioning** + cross-region replication.

---

## Phased Production Adoption Roadmap

1. **Phase 1 (Current PoC):** `storage-lib` extracted, OneDrive adapter verified, FastAPI + Postgres + React UI.
2. **Phase 2 (Hardening):** Replace `X-User-*` headers with JWT/OIDC, move `TOKEN_ENCRYPTION_KEY` to KMS/Key Vault, add async ClamAV malware scanning.
3. **Phase 3 (Scale):** Implement `S3Provider` behind `StorageProvider`, enable presigned URLs + S3 Versioning, and switch `STORAGE_PROVIDER=s3` via config.

---

## Recommendation

1. **PoC / Internal Spike:** Continue with **OneDrive (`OneDriveProvider`)** behind the `StorageProvider` adapter interface—it proves end-to-end cloud storage, UUID filename obfuscation, and backend-proxied streaming without provisioning AWS infrastructure.
2. **Production Rollout:** Implement an `S3Provider` (or `AzureBlobProvider`) behind the exact same `StorageProvider` ABC in `storage-lib/`, keeping `backend/` and `frontend/` unchanged.
