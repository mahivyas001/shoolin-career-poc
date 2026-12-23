import re
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, UploadFile, status
from sqlalchemy.orm import Session

from app.auth import CurrentUser, get_current_user
from app.database import get_db
from app.models import Candidate, FileRecord
from app.routers.files import get_provider
from app.schemas import CandidateResponse
from cloud_storage import StorageProvider

router = APIRouter(prefix="/candidates", tags=["candidates"])


def _sanitize_candidate_name(name: str) -> str:
    lowered = re.sub(r"\s+", "_", name.strip().lower())
    cleaned = re.sub(r"[^a-z0-9_]", "", lowered)
    cleaned = re.sub(r"_+", "_", cleaned).strip("_")
    return cleaned or "candidate"


def _build_candidate_storage_filename(db: Session, candidate_name: str, ext: str) -> str:
    base = f"{_sanitize_candidate_name(candidate_name)}_resume"
    existing = {
        row[0]
        for row in db.query(FileRecord.storage_filename)
        .filter(FileRecord.storage_filename.like(f"{base}%{ext}"))
        .all()
    }
    candidate_filename = f"{base}{ext}"
    if candidate_filename not in existing:
        return candidate_filename
    counter = 2
    while f"{base}_{counter}{ext}" in existing:
        counter += 1
    return f"{base}_{counter}{ext}"


@router.post("", response_model=CandidateResponse, status_code=status.HTTP_201_CREATED)
async def register_candidate(
    name: str = Form(...),
    email: str = Form(...),
    contact_number: str = Form(...),
    additional_info: str | None = Form(default=None),
    resume: UploadFile = File(...),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
    provider: StorageProvider = Depends(get_provider),
) -> CandidateResponse:
    if user.role == "recruiter_admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Recruiter admins cannot register candidates or upload resumes.",
        )

    if idempotency_key:
        existing_file = (
            db.query(FileRecord).filter(FileRecord.idempotency_key == idempotency_key).first()
        )
        if existing_file and existing_file.candidate_id:
            existing_cand = (
                db.query(Candidate).filter(Candidate.id == existing_file.candidate_id).first()
            )
            if existing_cand:
                resp = CandidateResponse.model_validate(existing_cand)
                resp.file = existing_file  # type: ignore[assignment]
                return resp

    file_bytes = await resume.read()
    original_name = resume.filename or "resume.pdf"
    ext = Path(original_name).suffix.lower() or ".pdf"
    target_filename = _build_candidate_storage_filename(db, name, ext)
    result = provider.upload(
        file_bytes=file_bytes,
        original_name=original_name,
        content_type=resume.content_type,
        target_filename=target_filename,
    )

    candidate = Candidate(
        name=name.strip(),
        email=email.strip(),
        contact_number=contact_number.strip(),
        additional_info=additional_info.strip() if additional_info else None,
        owner_id=user.user_id,
    )
    try:
        db.add(candidate)
        db.flush()

        record = FileRecord(
            candidate_id=candidate.id,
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
        db.add(record)
        db.commit()
        db.refresh(candidate)
        db.refresh(record)
    except Exception:
        db.rollback()
        try:
            provider.delete(result.provider_file_id)
        except Exception:
            pass
        raise

    resp = CandidateResponse.model_validate(candidate)
    resp.file = record  # type: ignore[assignment]
    return resp


@router.get("", response_model=list[CandidateResponse])
def list_candidates(
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[CandidateResponse]:
    query = db.query(Candidate)
    if user.role == "candidate":
        query = query.filter(Candidate.owner_id == user.user_id)
    candidates = query.order_by(Candidate.created_at.desc()).all()
    results: list[CandidateResponse] = []
    for cand in candidates:
        file_rec = (
            db.query(FileRecord)
            .filter(FileRecord.candidate_id == cand.id)
            .order_by(FileRecord.created_at.desc())
            .first()
        )
        item = CandidateResponse.model_validate(cand)
        item.file = file_rec  # type: ignore[assignment]
        results.append(item)
    return results
