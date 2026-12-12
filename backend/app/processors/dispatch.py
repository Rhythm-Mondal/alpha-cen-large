from __future__ import annotations

from pathlib import Path

from ..schemas import ExtractedInfo
from ..storage import StorageNotImplementedError, get_storage_adapter
from .base import DocumentSnapshot
from .csv import process_csv
from .errors import (
    ProcessorNotImplementedError,
    StorageMismatchError,
    StorageReadError,
    UnsupportedMimeTypeError,
)

_SPREADSHEET_MIME_TYPES = {
    "application/vnd.ms-excel",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}

_IMAGE_EXTENSIONS = {
    ".png",
    ".jpg",
    ".jpeg",
    ".tif",
    ".tiff",
    ".webp",
    ".gif",
    ".bmp",
}


def process_document_content(
    snapshot: DocumentSnapshot,
) -> tuple[ExtractedInfo, bool]:
    mime = (snapshot.content_type or "").split(";", 1)[0].strip().lower()
    extension = Path(snapshot.filename).suffix.lower()

    if extension == ".csv" or mime in {
        "text/csv",
        "application/csv",
        "text/comma-separated-values",
    }:
        return process_csv(_read_content(snapshot))

    if extension == ".pdf" or mime == "application/pdf":
        raise ProcessorNotImplementedError(
            "PDF processing is not implemented yet",
            mime_type=mime,
        )

    if mime.startswith("image/") or extension in _IMAGE_EXTENSIONS:
        raise ProcessorNotImplementedError(
            "Image processing is not implemented yet",
            mime_type=mime,
        )

    if extension in {".xls", ".xlsx"} or mime in _SPREADSHEET_MIME_TYPES:
        raise ProcessorNotImplementedError(
            "Spreadsheet processing is not implemented yet",
            mime_type=mime,
        )

    raise UnsupportedMimeTypeError(
        "Unsupported file type",
        mime_type=mime,
        filename=snapshot.filename,
    )


def _read_content(snapshot: DocumentSnapshot) -> bytes:
    adapter = get_storage_adapter()
    if snapshot.storage_service != adapter.name:
        raise StorageMismatchError(
            f"Document is stored with '{snapshot.storage_service}', "
            f"but the active storage backend is '{adapter.name}'"
        )

    try:
        return adapter.read(snapshot.storage_key)
    except StorageNotImplementedError as exc:
        raise StorageReadError("Storage backend does not support reading") from exc
    except OSError as exc:
        raise StorageReadError("Could not read the stored file", error=str(exc)) from exc
