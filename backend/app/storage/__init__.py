from __future__ import annotations

from functools import lru_cache

from ..config import Settings, get_settings
from .base import (
    StorageAdapter,
    StorageError,
    StorageNotImplementedError,
    StoredObject,
    UploadRejectedError,
    UploadSource,
    UploadTarget,
    UploadTooLargeError,
    UploadTooSmallError,
)
from .local import LocalStorageAdapter
from .s3 import S3StorageAdapter

_ADAPTERS: dict[str, type[StorageAdapter]] = {
    "local": LocalStorageAdapter,
    "s3": S3StorageAdapter,
}


def create_storage_adapter(settings: Settings) -> StorageAdapter:
    backend = settings.storage_backend.lower()
    try:
        adapter_class = _ADAPTERS[backend]
    except KeyError as exc:
        supported = ", ".join(sorted(_ADAPTERS))
        raise ValueError(
            f"Unsupported storage backend '{settings.storage_backend}'. "
            f"Supported backends: {supported}"
        ) from exc
    return adapter_class(settings)


@lru_cache
def get_storage_adapter() -> StorageAdapter:
    return create_storage_adapter(get_settings())


__all__ = [
    "StorageAdapter",
    "StorageError",
    "StorageNotImplementedError",
    "StoredObject",
    "UploadRejectedError",
    "UploadSource",
    "UploadTarget",
    "UploadTooLargeError",
    "UploadTooSmallError",
    "create_storage_adapter",
    "get_storage_adapter",
]
