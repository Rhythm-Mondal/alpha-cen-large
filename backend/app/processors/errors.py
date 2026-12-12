from __future__ import annotations

from typing import Any


class ProcessingError(Exception):
    code = "processing_error"

    def __init__(self, message: str, **details: Any) -> None:
        super().__init__(message)
        self.message = message
        self.details = details

    def to_error_message(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, **self.details}


class LLMConfigurationError(ProcessingError):
    code = "llm_not_configured"


class LLMMappingError(ProcessingError):
    code = "llm_mapping_error"


class CsvParseError(ProcessingError):
    code = "csv_parse_error"


class UnsupportedMimeTypeError(ProcessingError):
    code = "unsupported_mime_type"


class ProcessorNotImplementedError(ProcessingError):
    code = "processor_not_implemented"


class StorageReadError(ProcessingError):
    code = "storage_read_error"


class StorageMismatchError(ProcessingError):
    code = "storage_backend_mismatch"
