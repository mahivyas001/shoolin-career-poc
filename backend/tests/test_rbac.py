import os

os.environ["DATABASE_URL"] = "sqlite:///:memory:"

from collections.abc import Iterator
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app
from app.routers.files import get_provider
from cloud_storage import (
    FileMetadata,
    StorageNotFoundError,
    StorageProvider,
    UploadResult,
    validate_resume,
)


class InMemoryStorageProvider(StorageProvider):
    """In-memory StorageProvider mock for fast, isolated RBAC tests."""

    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}

    def upload(
        self,
        file_bytes: bytes,
        original_name: str,
        content_type: str | None = None,
        target_filename: str | None = None,
    ) -> UploadResult:
        ext, mime = validate_resume(file_bytes, original_name, content_type=content_type)
        file_id = f"mock-{uuid.uuid4()}"
        self.files[file_id] = file_bytes
        return UploadResult(
            provider="onedrive",
            provider_file_id=file_id,
            storage_filename=target_filename or f"{uuid.uuid4()}{ext}",
            size_bytes=len(file_bytes),
            mime_type=mime,
            storage_path=f"/drive/special/approot/{target_filename or f'mock{ext}'}",
        )

    def download_stream(self, provider_file_id: str, chunk_size: int = 65536) -> Iterator[bytes]:
        if provider_file_id not in self.files:
            raise StorageNotFoundError("Not found")
        yield self.files[provider_file_id]

    def replace(
        self,
        provider_file_id: str,
        file_bytes: bytes,
        original_name: str = "document.pdf",
        content_type: str | None = None,
    ) -> UploadResult:
        _, mime = validate_resume(file_bytes, original_name, content_type=content_type)
        if provider_file_id not in self.files:
            raise StorageNotFoundError("Not found")
        self.files[provider_file_id] = file_bytes
        return UploadResult(
            provider="onedrive",
            provider_file_id=provider_file_id,
            storage_filename="replaced.pdf",
            size_bytes=len(file_bytes),
            mime_type=mime,
            storage_path=f"/drive/items/{provider_file_id}",
        )

    def delete(self, provider_file_id: str) -> None:
        self.files.pop(provider_file_id, None)

    def get_metadata(self, provider_file_id: str) -> FileMetadata:
        if provider_file_id not in self.files:
            raise StorageNotFoundError("Not found")
        return FileMetadata(
            provider="onedrive",
            provider_file_id=provider_file_id,
            name="mock.pdf",
            size_bytes=len(self.files[provider_file_id]),
            mime_type="application/pdf",
            storage_path=f"/drive/items/{provider_file_id}",
        )

    def list_files(self) -> list[FileMetadata]:
        return [self.get_metadata(fid) for fid in self.files]

    def check_connection(self) -> bool:
        return True


@pytest.fixture()
def client() -> Iterator[TestClient]:
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)

    mock_provider = InMemoryStorageProvider()

    def override_get_db() -> Iterator[Session]:
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_provider] = lambda: mock_provider

    with TestClient(app) as test_client:
        yield test_client

    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)


VALID_PDF = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF"
UPDATED_PDF = b"%PDF-1.4\n%updated\n%%EOF"


def _upload_as(client: TestClient, user_id: str, role: str, filename: str = "cv.pdf") -> dict:
    resp = client.post(
        "/files/upload",
        headers={"X-User-Id": user_id, "X-User-Role": role},
        files={"file": (filename, VALID_PDF, "application/pdf")},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_candidate_can_only_access_own_files(client: TestClient) -> None:
    c1_file = _upload_as(client, "cand-1", "candidate", "c1.pdf")
    c2_file = _upload_as(client, "cand-2", "candidate", "c2.pdf")

    # cand-1 lists only c1_file
    list_resp = client.get("/files", headers={"X-User-Id": "cand-1", "X-User-Role": "candidate"})
    assert list_resp.status_code == 200
    ids = [item["id"] for item in list_resp.json()]
    assert ids == [c1_file["id"]]

    # cand-1 cannot download, replace, or delete cand-2's file
    assert (
        client.get(
            f"/files/{c2_file['id']}/download",
            headers={"X-User-Id": "cand-1", "X-User-Role": "candidate"},
        ).status_code
        == 403
    )
    assert (
        client.put(
            f"/files/{c2_file['id']}",
            headers={"X-User-Id": "cand-1", "X-User-Role": "candidate"},
            files={"file": ("hack.pdf", UPDATED_PDF, "application/pdf")},
        ).status_code
        == 403
    )
    assert (
        client.delete(
            f"/files/{c2_file['id']}",
            headers={"X-User-Id": "cand-1", "X-User-Role": "candidate"},
        ).status_code
        == 403
    )

    # cand-1 can download, replace, and soft-delete their own file
    dl_resp = client.get(
        f"/files/{c1_file['id']}/download",
        headers={"X-User-Id": "cand-1", "X-User-Role": "candidate"},
    )
    assert dl_resp.status_code == 200
    assert dl_resp.content == VALID_PDF

    rep_resp = client.put(
        f"/files/{c1_file['id']}",
        headers={"X-User-Id": "cand-1", "X-User-Role": "candidate"},
        files={"file": ("c1_v2.pdf", UPDATED_PDF, "application/pdf")},
    )
    assert rep_resp.status_code == 200
    assert rep_resp.json()["original_filename"] == "c1_v2.pdf"

    del_resp = client.delete(
        f"/files/{c1_file['id']}",
        headers={"X-User-Id": "cand-1", "X-User-Role": "candidate"},
    )
    assert del_resp.status_code == 200
    assert del_resp.json()["is_deleted"] is True


def test_recruiter_admin_can_modify_active_but_not_upload_or_perm_delete(client: TestClient) -> None:
    c1_file = _upload_as(client, "cand-1", "candidate", "c1.pdf")
    headers = {"X-User-Id": "recruiter-1", "X-User-Role": "recruiter_admin"}

    # Can list and download active candidate files
    assert len(client.get("/files", headers=headers).json()) == 1
    assert client.get(f"/files/{c1_file['id']}/download", headers=headers).status_code == 200

    # Cannot upload or permanently delete
    assert (
        client.post(
            "/files/upload",
            headers=headers,
            files={"file": ("r.pdf", VALID_PDF, "application/pdf")},
        ).status_code
        == 403
    )
    assert client.delete(f"/files/{c1_file['id']}/permanent", headers=headers).status_code == 403

    # Can replace and soft-delete active candidate files
    rep_resp = client.put(
        f"/files/{c1_file['id']}",
        headers=headers,
        files={"file": ("recruiter_edit.pdf", UPDATED_PDF, "application/pdf")},
    )
    assert rep_resp.status_code == 200
    assert rep_resp.json()["original_filename"] == "recruiter_edit.pdf"

    del_resp = client.delete(f"/files/{c1_file['id']}", headers=headers)
    assert del_resp.status_code == 200
    assert del_resp.json()["is_deleted"] is True

    # Cannot see soft-deleted files even with include_deleted=true
    assert client.get("/files?include_deleted=true", headers=headers).json() == []


def test_admin_has_full_access_including_permanent_delete(client: TestClient) -> None:
    c1_file = _upload_as(client, "cand-1", "candidate", "c1.pdf")
    admin_headers = {"X-User-Id": "admin-1", "X-User-Role": "admin"}

    # Admin soft-deletes cand-1's file
    del_resp = client.delete(f"/files/{c1_file['id']}", headers=admin_headers)
    assert del_resp.status_code == 200
    assert del_resp.json()["is_deleted"] is True

    # Hidden by default, visible with include_deleted=true
    assert client.get("/files", headers=admin_headers).json() == []
    with_deleted = client.get("/files?include_deleted=true", headers=admin_headers).json()
    assert len(with_deleted) == 1
    assert with_deleted[0]["id"] == c1_file["id"]

    # Admin can still download & replace
    assert client.get(f"/files/{c1_file['id']}/download", headers=admin_headers).status_code == 200
    assert (
        client.put(
            f"/files/{c1_file['id']}",
            headers=admin_headers,
            files={"file": ("admin_edit.pdf", UPDATED_PDF, "application/pdf")},
        ).status_code
        == 200
    )

    # Admin permanently deletes the soft-deleted file
    perm_resp = client.delete(f"/files/{c1_file['id']}/permanent", headers=admin_headers)
    assert perm_resp.status_code == 200
    assert client.get("/files?include_deleted=true", headers=admin_headers).json() == []


def test_candidate_registration_idempotency_and_provider_endpoints(client: TestClient) -> None:
    headers = {"X-User-Id": "cand-1", "X-User-Role": "candidate", "Idempotency-Key": "idem-123"}
    data = {
        "name": "Asha Rao",
        "email": "asha@example.com",
        "contact_number": "+91-9876543210",
        "additional_info": "Backend Engineer",
    }
    r1 = client.post(
        "/candidates",
        headers=headers,
        data=data,
        files={"resume": ("asha.pdf", VALID_PDF, "application/pdf")},
    )
    assert r1.status_code == 201, r1.text
    r2 = client.post(
        "/candidates",
        headers=headers,
        data=data,
        files={"resume": ("asha.pdf", VALID_PDF, "application/pdf")},
    )
    assert r2.status_code == 201
    assert r1.json()["id"] == r2.json()["id"]
    assert r1.json()["file"]["id"] == r2.json()["file"]["id"]

    # Provider check & metadata endpoints
    assert client.get("/files/provider/check", headers=headers).json() == {"connected": True}
    file_id = r1.json()["file"]["id"]
    assert client.get(f"/files/{file_id}/provider-metadata", headers=headers).status_code == 200
    assert client.get("/files/provider/list", headers=headers).status_code == 403
    assert (
        client.get(
            "/files/provider/list",
            headers={"X-User-Id": "admin-1", "X-User-Role": "admin"},
        ).status_code
        == 200
    )


def test_compensating_delete_when_db_commit_fails(client: TestClient) -> None:
    from unittest.mock import patch

    mock_provider: InMemoryStorageProvider = app.dependency_overrides[get_provider]()
    assert len(mock_provider.files) == 0

    with patch("sqlalchemy.orm.Session.commit", side_effect=RuntimeError("DB down")):
        with pytest.raises(RuntimeError, match="DB down"):
            client.post(
                "/files/upload",
                headers={"X-User-Id": "cand-1", "X-User-Role": "candidate"},
                files={"file": ("orphan.pdf", VALID_PDF, "application/pdf")},
            )

    # Compensating delete must have removed the uploaded file from provider
    assert len(mock_provider.files) == 0


def test_candidate_resume_naming_and_collision_suffix(client: TestClient) -> None:
    headers = {"X-User-Id": "cand-1", "X-User-Role": "candidate"}
    r1 = client.post(
        "/candidates",
        headers=headers,
        data={"name": "Rahul Sharma!", "email": "r1@example.com", "contact_number": "111"},
        files={"resume": ("my_cv.pdf", VALID_PDF, "application/pdf")},
    )
    assert r1.status_code == 201
    assert r1.json()["file"]["storage_filename"] == "rahul_sharma_resume.pdf"

    r2 = client.post(
        "/candidates",
        headers=headers,
        data={"name": "Rahul Sharma", "email": "r2@example.com", "contact_number": "222"},
        files={"resume": ("my_cv.pdf", VALID_PDF, "application/pdf")},
    )
    assert r2.status_code == 201
    assert r2.json()["file"]["storage_filename"] == "rahul_sharma_resume_2.pdf"
