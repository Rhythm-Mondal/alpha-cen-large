from __future__ import annotations

import logging

from .celery_app import celery_app

logger = logging.getLogger(__name__)


@celery_app.task(name="app.tasks.process_document")
def process_document(document_id: str) -> str:
    """Stub processing task; real extraction will be implemented later."""
    logger.info("Processing stub invoked for document %s", document_id)
    return document_id
