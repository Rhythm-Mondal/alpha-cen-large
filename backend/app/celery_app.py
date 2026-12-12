from __future__ import annotations

from celery import Celery

from .config import get_settings

_settings = get_settings()

PROCESS_DOCUMENT_TASK = "app.tasks.process_document"

celery_app = Celery(
    "alpha_cen_large",
    broker=_settings.celery_broker_url,
    include=["app.tasks"],
)
celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    broker_connection_retry_on_startup=True,
    task_ignore_result=True,
)

# Celery's CLI looks for an attribute named "app" (or "celery").
app = celery_app
