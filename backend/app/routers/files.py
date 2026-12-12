from __future__ import annotations

import mimetypes
import re
from datetime import datetime, timezone
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import func, literal_column, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..auth import require_jwt
from ..config import get_settings
from ..db import get_db
from ..models import Document, DocumentProcessLog, ExtractedData
from ..processing import ProcessingEnqueueError, enqueue_processing
from ..schemas import (
    ExtractedInfo,
    ExtractedInfoResponse,
    ExtractedInfoUpdate,
    FileListResponse,
    FileProcessingStatus,
    FileStatus,
    FileStatusResponse,
    FileSummary,
    ProcessingState,
    ProcessingStatus,
    ProcessingStatusBatchResponse,
    ReprocessResponse,
    UploadDescriptor,
    UploadInfo,
    UploadRequest,
    UploadRequestResponse,
)
from ..storage import StorageNotImplementedError, get_storage_adapter

router = APIRouter(tags=["files"], dependencies=[Depends(require_jwt)])

_SEARCH_SEPARATORS = re.compile(r"[._-]+")


def _safe_filename(raw: str) -> str:
    name = raw.replace("\\", "/").rsplit("/", 1)[-1].strip()
    name = "".join(character for character in name if character.isprintable() and character != "\x00")
    if len(name) > 255:
        name = name[:255]
    if name in {"", ".", ".."}:
        raise HTTPException(status_code=400, detail="Invalid filename")
    return name


def _normalize_search(value: str) -> str:
    return _SEARCH_SEPARATORS.sub(" ", value).strip()


def _to_summary(document: Document) -> FileSummary:
    return FileSummary(
        file_id=document.id.hex,
        filename=document.filename,
        content_type=document.content_type,
        size=document.size_bytes,
        status=FileStatus(document.status),
        created_at=document.created_at,
        updated_at=document.updated_at,
    )


def _parse_uuid(file_id: str, detail: str) -> UUID:
    try:
        return UUID(file_id)
    except ValueError:
        raise HTTPException(status_code=404, detail=detail) from None


def _extracted_data_response(record: ExtractedData) -> ExtractedInfoResponse:
    return ExtractedInfoResponse(
        file_id=record.document_id.hex,
        extracted_info=ExtractedInfo.model_validate(record.data or {}),
        require_review=record.require_review,
        approved=record.approved,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


@router.post(
    "/files/upload-request",
    response_model=UploadRequestResponse,
    status_code=201,
)
async def create_upload_request(
    body: UploadRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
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

    documents: list[Document] = []
    descriptors: list[UploadDescriptor] = []
    for filename, content_type, declared_size in validated:
        document_id = uuid4()
        file_id = document_id.hex
        try:
            target = adapter.prepare_upload(
                file_id=file_id,
                filename=filename,
                content_type=content_type,
                base_url=base_url,
            )
        except StorageNotImplementedError as exc:
            raise HTTPException(status_code=501, detail=str(exc)) from None

        documents.append(
            Document(
                id=document_id,
                filename=filename,
                content_type=content_type,
                size_bytes=declared_size,
                storage_service=adapter.name,
                storage_key=target.key,
                status=FileStatus.awaiting_upload.value,
            )
        )
        descriptors.append(
            UploadDescriptor(
                file_id=file_id,
                filename=filename,
                status=FileStatus.awaiting_upload,
                upload=UploadInfo(
                    url=target.url,
                    method=target.method,
                    fields=target.fields,
                    expires_at=target.expires_at,
                ),
            )
        )

    db.add_all(documents)
    await db.commit()

    return UploadRequestResponse(uploads=descriptors)


@router.get("/files", response_model=FileListResponse)
async def list_files(
    search: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: AsyncSession = Depends(get_db),
) -> FileListResponse:
    normalized_search = _normalize_search(search) if search else ""
    filters = []
    if normalized_search:
        tsquery = func.plainto_tsquery(
            literal_column("'simple'::regconfig"), normalized_search
        )
        filters.append(Document.ts_vector.op("@@")(tsquery))

    count_statement = select(func.count()).select_from(Document)
    if filters:
        count_statement = count_statement.where(*filters)
    total = await db.scalar(count_statement) or 0

    statement = select(Document)
    if filters:
        statement = statement.where(*filters)
    statement = statement.order_by(Document.created_at.desc()).offset(offset).limit(limit)

    result = await db.scalars(statement)
    documents = result.all()

    return FileListResponse(
        total=total, items=[_to_summary(document) for document in documents]
    )


@router.get(
    "/files/processing-status",
    response_model=ProcessingStatusBatchResponse,
)
async def get_processing_status(
    ids: list[UUID] = Query(...),
    db: AsyncSession = Depends(get_db),
) -> ProcessingStatusBatchResponse:
    unique_ids: list[UUID] = []
    seen: set[UUID] = set()
    for file_id in ids:
        if file_id not in seen:
            seen.add(file_id)
            unique_ids.append(file_id)

    if not unique_ids:
        raise HTTPException(status_code=400, detail="At least one file id is required")
    if len(unique_ids) > 200:
        raise HTTPException(
            status_code=400,
            detail="At most 200 file ids can be requested at once",
        )

    statement = (
        select(DocumentProcessLog)
        .where(DocumentProcessLog.document_id.in_(unique_ids))
        .distinct(DocumentProcessLog.document_id)
        .order_by(
            DocumentProcessLog.document_id,
            DocumentProcessLog.created_at.desc(),
            DocumentProcessLog.serial.desc(),
        )
    )
    logs = (await db.scalars(statement)).all()
    latest_by_document = {log.document_id: log for log in logs}

    items: list[FileProcessingStatus] = []
    for document_id in unique_ids:
        log = latest_by_document.get(document_id)
        processing = None
        if log is not None:
            processing = ProcessingState(
                status=ProcessingStatus(log.status),
                error_message=log.error_message,
                updated_at=log.created_at,
                log_serial=log.serial,
            )
        items.append(
            FileProcessingStatus(file_id=document_id.hex, processing=processing)
        )

    return ProcessingStatusBatchResponse(items=items)


# The status endpoint is a stub until processing is implemented.
# It is intentionally not backed by the database or by any persisted state.

@router.get("/files/{file_id}/status", response_model=FileStatusResponse)
async def get_file_status(file_id: str) -> FileStatusResponse:
    return FileStatusResponse(
        file_id=file_id,
        status=FileStatus.uploaded,
        error=None,
        updated_at=datetime.now(timezone.utc),
    )


@router.post("/files/{file_id}/reprocess", response_model=ReprocessResponse)
async def reprocess_file(
    file_id: str, db: AsyncSession = Depends(get_db)
) -> ReprocessResponse:
    document_id = _parse_uuid(file_id, "File not found")
    document = await db.scalar(
        select(Document).where(Document.id == document_id).with_for_update()
    )
    if document is None:
        raise HTTPException(status_code=404, detail="File not found")
    if document.status != FileStatus.uploaded.value:
        raise HTTPException(status_code=409, detail="File has not been uploaded yet")

    latest_log = await db.scalar(
        select(DocumentProcessLog)
        .where(DocumentProcessLog.document_id == document.id)
        .order_by(
            DocumentProcessLog.created_at.desc(),
            DocumentProcessLog.serial.desc(),
        )
        .limit(1)
    )
    if latest_log is not None and latest_log.status in (
        ProcessingStatus.queued.value,
        ProcessingStatus.processing.value,
    ):
        raise HTTPException(
            status_code=409, detail="File processing is already queued or running"
        )

    try:
        queued_log = await enqueue_processing(db, document)
    except ProcessingEnqueueError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None

    return ReprocessResponse(
        file_id=document.id.hex,
        status=ProcessingStatus.queued,
        detail="File queued for reprocessing.",
        updated_at=queued_log.created_at,
    )


@router.get("/files/{file_id}/extracted-info", response_model=ExtractedInfoResponse)
async def get_extracted_info(
    file_id: str, db: AsyncSession = Depends(get_db)
) -> ExtractedInfoResponse:
    record = await db.get(
        ExtractedData, _parse_uuid(file_id, "Extracted data not found")
    )
    if record is None:
        raise HTTPException(status_code=404, detail="Extracted data not found")
    return _extracted_data_response(record)


@router.patch("/files/{file_id}/extracted-info", response_model=ExtractedInfoResponse)
async def update_extracted_info(
    file_id: str,
    body: ExtractedInfoUpdate,
    db: AsyncSession = Depends(get_db),
) -> ExtractedInfoResponse:
    record = await db.get(
        ExtractedData, _parse_uuid(file_id, "Extracted data not found")
    )
    if record is None:
        raise HTTPException(status_code=404, detail="Extracted data not found")

    updates = body.model_dump(mode="json", exclude_unset=True)
    if updates.get("extras") is None:
        updates.pop("extras", None)
    require_review = updates.pop("require_review", None)
    approved = updates.pop("approved", None)

    if updates:
        data = dict(record.data or {})
        data.update(updates)
        record.data = data
    if require_review is not None:
        record.require_review = require_review
    if approved is not None:
        record.approved = approved

    if updates or require_review is not None or approved is not None:
        try:
            await db.commit()
        except IntegrityError:
            await db.rollback()
            raise HTTPException(
                status_code=409, detail="Invoice number already exists"
            ) from None

    return _extracted_data_response(record)
