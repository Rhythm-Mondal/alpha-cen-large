from __future__ import annotations

import logging

from sqlalchemy.ext.asyncio import AsyncSession

from .models import Document, DocumentProcessLog
from .schemas import ProcessingStatus
from .tasks import process_document

logger = logging.getLogger(__name__)


class ProcessingEnqueueError(Exception):
    """Raised when a processing task could not be published."""


async def enqueue_processing(
    db: AsyncSession, document: Document
) -> DocumentProcessLog:
    """Record a queued event and publish the processing task.

    The caller's pending changes (e.g. the document upload update) are
    committed together with the queued log, so the queued event is durable
    before the worker can start.
    """
    queued_log = DocumentProcessLog(
        document_id=document.id,
        status=ProcessingStatus.queued.value,
    )
    db.add(queued_log)
    await db.commit()

    try:
        process_document.delay(document.id.hex)
    except Exception as exc:
        logger.exception(
            "Failed to enqueue processing for document %s", document.id.hex
        )
        failed_log = DocumentProcessLog(
            document_id=document.id,
            status=ProcessingStatus.failed.value,
            error_message={
                "message": "Failed to enqueue processing task",
                "type": type(exc).__name__,
                "error": str(exc),
            },
        )
        db.add(failed_log)
        await db.commit()
        raise ProcessingEnqueueError(
            "Failed to enqueue processing task"
        ) from exc

    return queued_log
