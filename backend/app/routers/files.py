from __future__ import annotations

import mimetypes
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from ..auth import require_jwt
from ..config import get_settings
from ..schemas import (
    ExtractedInfo,
    ExtractedInfoResponse,
    ExtractedInfoUpdate,
    FileListResponse,
    FileStatus,
    FileStatusResponse,
    FileSummary,
    ReprocessResponse,
    UploadDescriptor,
    UploadInfo,
    UploadRequest,
    UploadRequestResponse,
)
from ..storage import StorageNotImplementedError, get_storage_adapter
from ..store import FileRecord, store

router = APIRouter(tags=["files"], dependencies=[Depends(require_jwt)])


def _safe_filename(raw: str) -> str:
    name = raw.replace("\\", "/").rsplit("/", 1)[-1].strip()
    name = "".join(character for character in name if character.isprintable() and character != "\x00")
    if len(name) > 255:
        name = name[:255]
    if name in {"", ".", ".."}:
        raise HTTPException(status_code=400, detail="Invalid filename")
    return name


def _get_record(file_id: str) -> FileRecord:
    record = store.get(file_id)
    if record is None:
        raise HTTPException(status_code=404, detail="File not found")
    return record


def _to_summary(record: FileRecord) -> FileSummary:
    return FileSummary(
        file_id=record.file_id,
        filename=record.filename,
        content_type=record.content_type,
        size=record.size,
        status=record.status,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


def _require_extracted_info(record: FileRecord) -> ExtractedInfo:
    if record.status != FileStatus.completed:
        raise HTTPException(
            status_code=409,
            detail="Extracted info is available only after processing completes",
        )
    return ExtractedInfo.model_validate(record.extracted_info or {})


@router.post(
    "/files/upload-request",
    response_model=UploadRequestResponse,
    status_code=201,
)
async def create_upload_request(
    body: UploadRequest, request: Request
) -> UploadRequestResponse:
    settings = get_settings()
    if len(body.files) > settings.max_files_per_request:
        raise HTTPException(
            status_code=400,
            detail=f"At most {settings.max_files_per_request} files can be requested at once",
        )

    # Validate everything up front so a bad entry does not leave partial records.
    validated: list[tuple[str, str, int]] = []
    for spec in body.files:
        filename = _safe_filename(spec.filename)
        if spec.size is not None and spec.size > settings.max_upload_size_bytes:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"'{filename}' exceeds the maximum upload size of "
                    f"{settings.max_upload_size_bytes} bytes"
                ),
            )
        content_type = (
            spec.content_type
            or mimetypes.guess_type(filename)[0]
            or "application/octet-stream"
        )
        validated.append((filename, content_type, spec.size or 0))

    base_url = settings.public_base_url.rstrip("/") or str(request.base_url).rstrip("/")
    adapter = get_storage_adapter()

    records: list[FileRecord] = []
    descriptors: list[UploadDescriptor] = []
    for filename, content_type, declared_size in validated:
        file_id = uuid4().hex
        try:
            target = adapter.prepare_upload(
                file_id=file_id,
                filename=filename,
                content_type=content_type,
                base_url=base_url,
            )
        except StorageNotImplementedError as exc:
            raise HTTPException(status_code=501, detail=str(exc)) from None

        record = FileRecord(
            file_id=file_id,
            filename=filename,
            content_type=content_type,
            size=declared_size,
            status=FileStatus.awaiting_upload,
            storage_backend=adapter.name,
            storage_key=target.key,
            upload_policy_expires_at=target.expires_at,
        )
        records.append(record)
        descriptors.append(
            UploadDescriptor(
                file_id=file_id,
                filename=filename,
                status=record.status,
                upload=UploadInfo(
                    url=target.url,
                    method=target.method,
                    fields=target.fields,
                    expires_at=target.expires_at,
                ),
            )
        )

    for record in records:
        store.create(record)

    return UploadRequestResponse(uploads=descriptors)


@router.get("/files", response_model=FileListResponse)
async def list_files(
    search: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> FileListResponse:
    total, records = store.list(search=search, limit=limit, offset=offset)
    return FileListResponse(total=total, items=[_to_summary(record) for record in records])


@router.get("/files/{file_id}/status", response_model=FileStatusResponse)
async def get_file_status(file_id: str) -> FileStatusResponse:
    record = _get_record(file_id)
    return FileStatusResponse(
        file_id=record.file_id,
        status=record.status,
        error=record.error,
        updated_at=record.updated_at,
    )


@router.post("/files/{file_id}/reprocess", response_model=ReprocessResponse)
async def reprocess_file(file_id: str) -> ReprocessResponse:
    record = _get_record(file_id)
    if record.status == FileStatus.awaiting_upload:
        raise HTTPException(status_code=409, detail="File has not been uploaded yet")
    if record.status in (FileStatus.queued, FileStatus.processing):
        raise HTTPException(
            status_code=409, detail="File processing is already queued or running"
        )

    store.touch(record, status=FileStatus.queued, extracted_info=None, error=None)
    return ReprocessResponse(
        file_id=record.file_id,
        status=record.status,
        detail="File queued for reprocessing. The processing worker is not implemented yet.",
        updated_at=record.updated_at,
    )


@router.get("/files/{file_id}/extracted-info", response_model=ExtractedInfoResponse)
async def get_extracted_info(file_id: str) -> ExtractedInfoResponse:
    record = _get_record(file_id)
    extracted_info = _require_extracted_info(record)
    return ExtractedInfoResponse(
        file_id=record.file_id,
        status=record.status,
        extracted_info=extracted_info,
        updated_at=record.updated_at,
    )


@router.patch("/files/{file_id}/extracted-info", response_model=ExtractedInfoResponse)
async def update_extracted_info(
    file_id: str, body: ExtractedInfoUpdate
) -> ExtractedInfoResponse:
    record = _get_record(file_id)
    current = _require_extracted_info(record)

    merged = current.model_dump()
    merged.update(body.model_dump(exclude_unset=True))
    updated = ExtractedInfo.model_validate(merged)
    store.touch(record, extracted_info=updated.model_dump())

    return ExtractedInfoResponse(
        file_id=record.file_id,
        status=record.status,
        extracted_info=updated,
        updated_at=record.updated_at,
    )
