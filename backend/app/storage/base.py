from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol


class StorageError(Exception):
    """Base error for storage operations."""


class StorageNotImplementedError(StorageError):
    """Raised when a configured storage backend is not implemented yet."""


class UploadRejectedError(StorageError):
    """Raised when an upload signature or policy is invalid."""


class UploadTooLargeError(StorageError):
    """Raised when an upload exceeds the policy's maximum size."""


class UploadTooSmallError(StorageError):
    """Raised when an upload is below the policy's minimum size."""


class UploadSource(Protocol):
    """Minimal file-like source the adapters can read upload bytes from."""

    content_type: str | None

    async def read(self, size: int = -1) -> bytes: ...


@dataclass(frozen=True)
class UploadTarget:
    """Provider-specific instructions for uploading one file."""

    key: str
    url: str
    method: str
    fields: dict[str, str]
    expires_at: datetime


@dataclass(frozen=True)
class StoredObject:
    """Result of accepting an upload."""

    key: str
    size: int
    content_type: str | None


class StorageAdapter(ABC):
    name: str

    @abstractmethod
    def prepare_upload(
        self,
        *,
        file_id: str,
        filename: str,
        content_type: str,
        base_url: str,
    ) -> UploadTarget:
        """Build the upload descriptor for one file."""

    async def accept_upload(
        self,
        *,
        key: str,
        policy: str,
        signature: str,
        source: UploadSource,
    ) -> StoredObject:
        raise StorageNotImplementedError(
            f"Storage backend '{self.name}' does not accept uploads through the API"
        )

    def ensure_ready(self) -> None:
        """Run provider-specific startup checks."""

    def read(self, key: str) -> bytes:
        raise StorageNotImplementedError(
            f"Storage backend '{self.name}' does not support reading"
        )
