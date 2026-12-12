from __future__ import annotations

import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from .schemas import FileStatus


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class FileRecord:
    file_id: str
    filename: str
    content_type: str
    size: int
    status: FileStatus
    storage_backend: str
    storage_key: str
    upload_policy_expires_at: datetime
    created_at: datetime = field(default_factory=utcnow)
    updated_at: datetime = field(default_factory=utcnow)
    extracted_info: dict[str, Any] | None = None
    error: str | None = None
    uploading: bool = False


class FileStore:
    """In-memory metadata store. Stubbed persistence: cleared on restart."""

    def __init__(self) -> None:
        self._files: dict[str, FileRecord] = {}
        self._by_key: dict[str, str] = {}
        self._lock = threading.RLock()

    def create(self, record: FileRecord) -> None:
        with self._lock:
            self._files[record.file_id] = record
            self._by_key[record.storage_key] = record.file_id

    def get(self, file_id: str) -> FileRecord | None:
        with self._lock:
            return self._files.get(file_id)

    def get_by_key(self, key: str) -> FileRecord | None:
        with self._lock:
            file_id = self._by_key.get(key)
            return self._files.get(file_id) if file_id else None

    def list(
        self, *, search: str | None, limit: int, offset: int
    ) -> tuple[int, list[FileRecord]]:
        with self._lock:
            records = list(self._files.values())

        if search:
            needle = search.casefold()
            records = [record for record in records if needle in record.filename.casefold()]

        records.sort(key=lambda record: record.created_at, reverse=True)
        return len(records), records[offset : offset + limit]

    def reserve_upload(self, record: FileRecord) -> bool:
        with self._lock:
            if record.status != FileStatus.awaiting_upload or record.uploading:
                return False
            record.uploading = True
            return True

    def cancel_upload(self, record: FileRecord) -> None:
        with self._lock:
            record.uploading = False

    def finish_upload(self, record: FileRecord, *, size: int, content_type: str) -> None:
        with self._lock:
            record.uploading = False
            record.status = FileStatus.uploaded
            record.size = size
            record.content_type = content_type
            record.updated_at = utcnow()

    def touch(self, record: FileRecord, **changes: Any) -> None:
        with self._lock:
            for name, value in changes.items():
                setattr(record, name, value)
            record.updated_at = utcnow()


store = FileStore()
