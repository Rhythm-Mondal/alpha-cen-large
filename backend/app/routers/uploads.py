from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import Response

from ..storage import (
    StorageError,
    StorageNotImplementedError,
    UploadRejectedError,
    UploadTooLargeError,
    UploadTooSmallError,
    get_storage_adapter,
)
from ..store import store

router = APIRouter(tags=["uploads"])


@router.post("/uploads", status_code=204, response_class=Response)
async def upload_file(
    key: str = Form(...),
    policy: str = Form(...),
    signature: str = Form(...),
    file: UploadFile = File(...),
) -> Response:
    record = store.get_by_key(key)
    if record is None:
        raise HTTPException(status_code=404, detail="Unknown upload key")

    if not store.reserve_upload(record):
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
        store.finish_upload(
            record,
            size=stored.size,
            content_type=stored.content_type
            or record.content_type
            or "application/octet-stream",
        )
    except UploadRejectedError as exc:
        store.cancel_upload(record)
        raise HTTPException(status_code=403, detail=str(exc)) from None
    except UploadTooLargeError as exc:
        store.cancel_upload(record)
        raise HTTPException(status_code=413, detail=str(exc)) from None
    except UploadTooSmallError as exc:
        store.cancel_upload(record)
        raise HTTPException(status_code=400, detail=str(exc)) from None
    except StorageNotImplementedError as exc:
        store.cancel_upload(record)
        raise HTTPException(status_code=501, detail=str(exc)) from None
    except StorageError as exc:
        store.cancel_upload(record)
        raise HTTPException(status_code=500, detail=str(exc)) from None
    except Exception:
        store.cancel_upload(record)
        raise
    finally:
        await file.close()

    return Response(status_code=204)
