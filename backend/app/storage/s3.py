from __future__ import annotations

from ..config import Settings
from .base import (
    StorageAdapter,
    StorageNotImplementedError,
    StoredObject,
    UploadSource,
    UploadTarget,
)


class S3StorageAdapter(StorageAdapter):
    """Stub for AWS S3. Config is present; behavior will be added later."""

    name = "s3"

    def __init__(self, settings: Settings) -> None:
        self.bucket = settings.s3_bucket

    def prepare_upload(
        self,
        *,
        file_id: str,
        filename: str,
        content_type: str,
        base_url: str,
    ) -> UploadTarget:
        raise StorageNotImplementedError("S3 storage is not implemented yet")

    async def accept_upload(
        self,
        *,
        key: str,
        policy: str,
        signature: str,
        source: UploadSource,
    ) -> StoredObject:
        raise StorageNotImplementedError("S3 storage is not implemented yet")
