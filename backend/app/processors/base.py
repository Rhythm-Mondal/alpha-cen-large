import uuid
from dataclasses import dataclass


@dataclass(frozen=True)
class DocumentSnapshot:
    document_id: uuid.UUID
    filename: str
    content_type: str
    storage_service: str
    storage_key: str
