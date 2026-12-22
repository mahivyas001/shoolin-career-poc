import re
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, File, Header, HTTPException, Query, UploadFile, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.auth import CurrentUser, get_current_user
from app.database import get_db
from app.models import FileRecord
from app.onedrive_service import get_storage_provider
from app.schemas import FileResponse, ProviderFileMetadataResponse
from cloud_storage import StorageNotFoundError, StorageProvider

router = APIRouter(prefix="/files", tags=["files"])


def get_provider(db: Session = Depends(get_db)) -> StorageProvider:
    return get_storage_provider(db)


def _sanitize_filename(filename: str) -> str:
    cleaned = re.sub(r'[^A-Za-z0-9._-]', "_", filename)
    return cleaned or "document.pdf"


def _get_file_or_404(db: Session, file_id: str) -> FileRecord:
    record = db.query(FileRecord).filter(FileRecord.id == file_id).first()
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found.")
    return record


def _assert_can_read(user: CurrentUser, record: FileRecord) -> None:
    if record.is_deleted and user.role != "admin":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found.")
    if user.role == "candidate" and record.owner_id != user.user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Candidates can only access their own files.",
        )


def _assert_can_modify(user: CurrentUser, record: FileRecord) -> None:
    if user.role == "recruiter_admin":
        if record.is_deleted:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found.")
        return
    if user.role == "candidate":
        if record.is_deleted:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found.")
        if record.owner_id != user.user_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Candidates can only modify their own files.",
            )


@router.post("/upload", response_model=FileResponse, status_code=status.HTTP_201_CREATED)
async def upload_file(
    file: UploadFile = File(...),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
    provider: StorageProvider = Depends(get_provider),
) -> FileRecord:
    if user.role == "recruiter_admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Recruiter admins cannot upload files.",
        )
    if idempotency_key:
        existing = db.query(FileRecord).filter(FileRecord.idempotency_key == idempotency_key).first()
        if existing:
            return existing

    file_bytes = await file.read()
    original_name = file.filename or "document.pdf"
    result = provider.upload(
        file_bytes=file_bytes,
        original_name=original_name,
        content_type=file.content_type,
    )
    record = FileRecord(
        original_filename=original_name,
        storage_filename=result.storage_filename,
        provider=result.provider,
        provider_file_id=result.provider_file_id,
        owner_id=user.user_id,
        size_bytes=result.size_bytes,
        mime_type=result.mime_type,
        storage_path=result.storage_path,
        file_status="active",
        idempotency_key=idempotency_key,
    )
    try:
        db.add(record)
        db.commit()
        db.refresh(record)
    except Exception:
        db.rollback()
        try:
            provider.delete(result.provider_file_id)
        except Exception:
            pass
        raise
    return record


@router.get("", response_model=list[FileResponse])
def list_files(
    include_deleted: bool = Query(default=False),
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[FileRecord]:
    query = db.query(FileRecord)
    if user.role == "candidate":
        query = query.filter(FileRecord.owner_id == user.user_id, FileRecord.is_deleted.is_(False))
    elif user.role == "recruiter_admin":
        query = query.filter(FileRecord.is_deleted.is_(False))
    elif user.role == "admin":
        if not include_deleted:
            query = query.filter(FileRecord.is_deleted.is_(False))
    return query.order_by(FileRecord.created_at.desc()).all()


@router.get("/provider/check")
def check_provider_connection(
    _user: CurrentUser = Depends(get_current_user),
    provider: StorageProvider = Depends(get_provider),
) -> dict[str, bool]:
    return {"connected": provider.check_connection()}


@router.get("/provider/list", response_model=list[ProviderFileMetadataResponse])
def list_provider_files(
    user: CurrentUser = Depends(get_current_user),
    provider: StorageProvider = Depends(get_provider),
) -> list[ProviderFileMetadataResponse]:
    if user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only admins can list raw provider files.",
        )
    return [
        ProviderFileMetadataResponse(**item.__dict__)
        for item in provider.list_files()
    ]


@router.get("/{file_id}/provider-metadata", response_model=ProviderFileMetadataResponse)
def get_provider_file_metadata(
    file_id: str,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
    provider: StorageProvider = Depends(get_provider),
) -> ProviderFileMetadataResponse:
    record = _get_file_or_404(db, file_id)
    _assert_can_read(user, record)
    meta = provider.get_metadata(record.provider_file_id)
    return ProviderFileMetadataResponse(**meta.__dict__)


@router.get("/{file_id}/download")
def download_file(
    file_id: str,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
    provider: StorageProvider = Depends(get_provider),
) -> StreamingResponse:
    record = _get_file_or_404(db, file_id)
    _assert_can_read(user, record)

    safe_name = _sanitize_filename(record.original_filename)
    stream = provider.download_stream(record.provider_file_id)
    return StreamingResponse(
        stream,
        media_type=record.mime_type or "application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}"'},
    )


@router.put("/{file_id}", response_model=FileResponse)
async def replace_file(
    file_id: str,
    file: UploadFile = File(...),
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
    provider: StorageProvider = Depends(get_provider),
) -> FileRecord:
    record = _get_file_or_404(db, file_id)
    _assert_can_modify(user, record)

    file_bytes = await file.read()
    original_name = file.filename or record.original_filename
    result = provider.replace(
        provider_file_id=record.provider_file_id,
        file_bytes=file_bytes,
        original_name=original_name,
        content_type=file.content_type,
    )
    record.original_filename = original_name
    record.size_bytes = result.size_bytes
    record.mime_type = result.mime_type
    record.file_status = "active"
    db.commit()
    db.refresh(record)
    return record


@router.delete("/{file_id}", response_model=FileResponse)
def soft_delete_file(
    file_id: str,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> FileRecord:
    record = _get_file_or_404(db, file_id)
    _assert_can_modify(user, record)

    if not record.is_deleted:
        record.is_deleted = True
        record.file_status = "deleted"
        record.deleted_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(record)
    return record


@router.delete("/{file_id}/permanent")
def permanent_delete_file(
    file_id: str,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
    provider: StorageProvider = Depends(get_provider),
) -> dict[str, str]:
    if user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only admins can permanently delete files.",
        )
    record = _get_file_or_404(db, file_id)
    try:
        provider.delete(record.provider_file_id)
    except StorageNotFoundError:
        pass
    db.delete(record)
    db.commit()
    return {"detail": "File permanently deleted."}
