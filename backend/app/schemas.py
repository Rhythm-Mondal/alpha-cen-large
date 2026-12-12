from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, field_validator


class FileStatus(str, Enum):
    awaiting_upload = "awaiting_upload"
    uploaded = "uploaded"
    queued = "queued"
    processing = "processing"
    completed = "completed"
    failed = "failed"


class ProcessingStatus(str, Enum):
    queued = "queued"
    processing = "processing"
    completed = "completed"
    failed = "failed"


class UploadFileSpec(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    content_type: str | None = None
    size: int | None = Field(default=None, ge=0)

    @field_validator("filename")
    @classmethod
    def filename_must_not_be_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("filename must not be blank")
        return value


class UploadRequest(BaseModel):
    files: list[UploadFileSpec] = Field(min_length=1)


class UploadInfo(BaseModel):
    url: str
    method: str = "POST"
    fields: dict[str, str]
    expires_at: datetime


class UploadDescriptor(BaseModel):
    file_id: str
    filename: str
    status: FileStatus
    upload: UploadInfo


class UploadRequestResponse(BaseModel):
    uploads: list[UploadDescriptor]


class FileSummary(BaseModel):
    file_id: str
    filename: str
    content_type: str
    size: int
    status: FileStatus
    created_at: datetime
    updated_at: datetime


class FileListResponse(BaseModel):
    total: int
    items: list[FileSummary]


class ProcessingState(BaseModel):
    status: ProcessingStatus
    error_message: dict[str, Any] | None = None
    updated_at: datetime
    log_serial: int


class FileProcessingStatus(BaseModel):
    file_id: str
    processing: ProcessingState | None = None


class ProcessingStatusBatchResponse(BaseModel):
    items: list[FileProcessingStatus]


class FileStatusResponse(BaseModel):
    file_id: str
    status: FileStatus
    error: str | None = None
    updated_at: datetime


class ExtractedInfo(BaseModel):
    summary: str | None = None
    keywords: list[str] = Field(default_factory=list)
    entities: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ExtractedInfoUpdate(BaseModel):
    summary: str | None = None
    keywords: list[str] | None = None
    entities: list[str] | None = None
    metadata: dict[str, Any] | None = None


class ExtractedInfoResponse(BaseModel):
    file_id: str
    status: FileStatus
    extracted_info: ExtractedInfo
    updated_at: datetime


class ReprocessResponse(BaseModel):
    file_id: str
    status: FileStatus
    detail: str
    updated_at: datetime
