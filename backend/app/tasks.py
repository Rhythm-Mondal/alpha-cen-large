from __future__ import annotations

import logging
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .celery_app import PROCESS_DOCUMENT_TASK, celery_app
from .db_sync import SyncSessionLocal
from .models import Document, DocumentProcessLog, ExtractedData
from .processors.base import DocumentSnapshot
from .processors.dispatch import process_document_content
from .processors.errors import ProcessingError
from .schemas import ExtractedInfo, FileStatus, ProcessingStatus

logger = logging.getLogger(__name__)


@celery_app.task(name=PROCESS_DOCUMENT_TASK)
def process_document(document_id: str, queued_log_serial: int) -> None:
    try:
        _process_document(uuid.UUID(document_id), queued_log_serial)
    except Exception:
        logger.exception("Processing failed for document %s", document_id)
        raise


def _process_document(document_id: uuid.UUID, queued_log_serial: int) -> None:
    with SyncSessionLocal() as db:
        document = db.execute(
            select(Document).where(Document.id == document_id).with_for_update()
        ).scalar_one_or_none()
        if document is None:
            return

        latest = _latest_log(db, document_id)
        if (
            latest is None
            or latest.serial != queued_log_serial
            or latest.status != ProcessingStatus.queued.value
        ):
            return

        if document.status != FileStatus.uploaded.value:
            db.add(
                DocumentProcessLog(
                    document_id=document_id,
                    status=ProcessingStatus.failed.value,
                    error_message={
                        "code": "file_not_uploaded",
                        "message": "Document has not been uploaded",
                    },
                )
            )
            db.commit()
            return

        processing_log = DocumentProcessLog(
            document_id=document_id,
            status=ProcessingStatus.processing.value,
        )
        db.add(processing_log)
        db.commit()
        if processing_log.serial is None:
            db.refresh(processing_log)
        processing_serial = processing_log.serial

        snapshot = DocumentSnapshot(
            document_id=document.id,
            filename=document.filename,
            content_type=document.content_type,
            storage_service=document.storage_service,
            storage_key=document.storage_key,
        )

    try:
        extracted_info, require_review = process_document_content(snapshot)
    except ProcessingError as exc:
        _finalize(
            document_id,
            processing_serial,
            status=ProcessingStatus.failed.value,
            error_message=exc.to_error_message(),
        )
        raise
    except Exception as exc:
        _finalize(
            document_id,
            processing_serial,
            status=ProcessingStatus.failed.value,
            error_message={
                "code": "internal_error",
                "message": str(exc),
                "type": type(exc).__name__,
            },
        )
        raise

    try:
        _finalize(
            document_id,
            processing_serial,
            status=ProcessingStatus.completed.value,
            extracted_info=extracted_info,
            require_review=require_review,
        )
    except Exception as exc:
        error_message: dict[str, Any] = {
            "code": "extracted_data_write_error",
            "message": "Could not store extracted data",
            "type": type(exc).__name__,
            "error": str(exc),
        }
        if isinstance(exc, IntegrityError):
            error_message["code"] = "extracted_data_conflict"
            error_message["error"] = str(exc.orig)
        _finalize(
            document_id,
            processing_serial,
            status=ProcessingStatus.failed.value,
            error_message=error_message,
        )
        raise


def _latest_log(
    db: Session, document_id: uuid.UUID
) -> DocumentProcessLog | None:
    return db.execute(
        select(DocumentProcessLog)
        .where(DocumentProcessLog.document_id == document_id)
        .order_by(
            DocumentProcessLog.created_at.desc(),
            DocumentProcessLog.serial.desc(),
        )
        .limit(1)
    ).scalar_one_or_none()


def _finalize(
    document_id: uuid.UUID,
    processing_serial: int,
    *,
    status: str,
    extracted_info: ExtractedInfo | None = None,
    require_review: bool | None = None,
    error_message: dict[str, Any] | None = None,
) -> bool:
    with SyncSessionLocal() as db:
        document = db.execute(
            select(Document).where(Document.id == document_id).with_for_update()
        ).scalar_one_or_none()
        if document is None:
            return False

        latest = _latest_log(db, document_id)
        if (
            latest is None
            or latest.serial != processing_serial
            or latest.status != ProcessingStatus.processing.value
        ):
            return False

        if status == ProcessingStatus.completed.value:
            if extracted_info is None:
                raise ValueError("extracted_info is required for completed status")

            data = extracted_info.model_dump(mode="json")
            record = db.get(ExtractedData, document_id)
            if record is None:
                record = ExtractedData(
                    document_id=document_id,
                    data=data,
                    require_review=bool(require_review),
                    approved=False,
                )
                db.add(record)
            else:
                record.data = data
                record.require_review = bool(require_review)

        db.add(
            DocumentProcessLog(
                document_id=document_id,
                status=status,
                error_message=error_message,
            )
        )
        db.commit()
        return True
