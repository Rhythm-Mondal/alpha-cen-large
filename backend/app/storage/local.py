from __future__ import annotations

import os
from pathlib import Path
from uuid import uuid4

from ..config import Settings
from ..signing import UploadPolicyError, build_upload_policy, verify_upload_policy
from .base import (
    StoredObject,
    StorageAdapter,
    UploadRejectedError,
    UploadSource,
    UploadTarget,
    UploadTooLargeError,
    UploadTooSmallError,
)

_CHUNK_SIZE = 1024 * 1024


class LocalStorageAdapter(StorageAdapter):
    name = "local"

    def __init__(self, settings: Settings) -> None:
        self._root = settings.local_storage_root
        self._ttl_seconds = settings.upload_policy_ttl_seconds
        self._max_size_bytes = settings.max_upload_size_bytes
        self._signing_secret = settings.upload_signing_secret

    def ensure_ready(self) -> None:
        self._root.mkdir(parents=True, exist_ok=True)

    def read(self, key: str) -> bytes:
        return self._resolve_key(key).read_bytes()

    def prepare_upload(
        self,
        *,
        file_id: str,
        filename: str,
        content_type: str,
        base_url: str,
    ) -> UploadTarget:
        key = f"files/{file_id}/{filename}"
        policy_b64, signature, expires_at = build_upload_policy(
            key=key,
            max_size_bytes=self._max_size_bytes,
            ttl_seconds=self._ttl_seconds,
            secret=self._signing_secret,
        )
        return UploadTarget(
            key=key,
            url=f"{base_url.rstrip('/')}/api/v1/uploads",
            method="POST",
            fields={
                "key": key,
                "policy": policy_b64,
                "signature": signature,
            },
            expires_at=expires_at,
        )

    async def accept_upload(
        self,
        *,
        key: str,
        policy: str,
        signature: str,
        source: UploadSource,
    ) -> StoredObject:
        try:
            min_size, max_size = verify_upload_policy(
                policy_b64=policy,
                signature=signature,
                fields={"key": key},
                secret=self._signing_secret,
            )
        except UploadPolicyError as exc:
            raise UploadRejectedError(str(exc)) from exc

        destination = self._resolve_key(key)
        destination.parent.mkdir(parents=True, exist_ok=True)
        temp_path = destination.parent / f".tmp-{uuid4().hex}"
        size = 0
        try:
            with temp_path.open("wb") as output:
                while True:
                    chunk = await source.read(_CHUNK_SIZE)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > max_size:
                        raise UploadTooLargeError(
                            "Uploaded file exceeds the maximum allowed size"
                        )
                    output.write(chunk)

            if size < min_size:
                raise UploadTooSmallError(
                    "Uploaded file is smaller than the policy minimum"
                )

            os.replace(temp_path, destination)
        finally:
            temp_path.unlink(missing_ok=True)

        return StoredObject(
            key=key,
            size=size,
            content_type=source.content_type,
        )

    def _resolve_key(self, key: str) -> Path:
        root = self._root.resolve()
        destination = (root / key).resolve()
        if destination != root and root not in destination.parents:
            raise UploadRejectedError("Invalid storage key")
        return destination
