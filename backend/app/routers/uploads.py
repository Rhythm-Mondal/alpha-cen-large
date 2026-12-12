import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_db
from ..models import Document
from ..schemas import FileStatus
from ..storage import (
    StorageError,
    StorageNotImplementedError,
    UploadRejectedError,
    UploadTooLargeError,
    UploadTooSmallError,
    get_storage_adapter,
)
from ..tasks import process_document

router = APIRouter(tags=["uploads"])

logger = logging.getLogger(__name__)


@router.post("/uploads", status_code=204, response_class=Response)
async def upload_file(
    key: str = Form(...),
    policy: str = Form(...),
    signature: str = Form(...),
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
) -> Response:
    document = await db.scalar(select(Document).where(Document.storage_key == key))
    if document is None:
        raise HTTPException(status_code=404, detail="Unknown upload key")

    if document.status != FileStatus.awaiting_upload.value:
        raise HTTPException(
            status_code=409, detail="Upload already completed or in progress"
        )

    adapter = get_storage_adapter()
    try:
        stored = await adapter.accept_upload(
            key=key,
            policy=policy,
            signature=signature,
            source=file,
        )
        document.size_bytes = stored.size
        document.content_type = (
            stored.content_type
            or document.content_type
            or "application/octet-stream"
        )
        document.status = FileStatus.uploaded.value
        document.uploaded_at = datetime.now(timezone.utc)
        await db.commit()
    except UploadRejectedError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from None
    except UploadTooLargeError as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from None
    except UploadTooSmallError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    except StorageNotImplementedError as exc:
        raise HTTPException(status_code=501, detail=str(exc)) from None
    except StorageError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from None
    except Exception:
        await db.rollback()
        raise
    finally:
        await file.close()

    if adapter.name == "local":
        try:
            process_document.delay(document.id.hex)
        except Exception:
            logger.exception(
                "Failed to enqueue processing for document %s", document.id.hex
            )

    return Response(status_code=204)
