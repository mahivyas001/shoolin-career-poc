from datetime import datetime

from pydantic import BaseModel, ConfigDict


class FileResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    candidate_id: str | None = None
    original_filename: str
    storage_filename: str
    provider: str
    provider_file_id: str
    owner_id: str
    size_bytes: int
    mime_type: str
    storage_path: str
    file_status: str
    is_deleted: bool
    deleted_at: datetime | None
    created_at: datetime
    updated_at: datetime


class CandidateResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    email: str
    contact_number: str
    additional_info: str | None
    owner_id: str
    created_at: datetime
    file: FileResponse | None = None


class ProviderFileMetadataResponse(BaseModel):
    provider: str
    provider_file_id: str
    name: str
    size_bytes: int
    mime_type: str | None = None
    storage_path: str = ""
    created_at: str | None = None
    updated_at: str | None = None


class OneDriveStatusResponse(BaseModel):
    connected: bool
    expires_at: datetime | None = None
