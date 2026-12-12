"""Upload policy signing, modelled on an S3 presigned POST.

The local upload endpoint is authorized by a signed policy rather than a JWT.
The frontend treats the descriptor opaquely: it posts ``url`` with every entry
in ``fields`` as multipart form data and appends the ``file`` part last.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
from datetime import datetime, timedelta, timezone

_POLICY_TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


class UploadPolicyError(ValueError):
    """Raised when an upload policy or its signature is invalid."""


def sign_policy(policy_b64: str, secret: str) -> str:
    return hmac.new(
        secret.encode("utf-8"), policy_b64.encode("ascii"), hashlib.sha256
    ).hexdigest()


def build_upload_policy(
    *, key: str, max_size_bytes: int, ttl_seconds: int, secret: str
) -> tuple[str, str, datetime]:
    expires_at = datetime.now(timezone.utc) + timedelta(seconds=ttl_seconds)
    policy = {
        "expiration": expires_at.strftime(_POLICY_TIME_FORMAT),
        "conditions": [
            {"key": key},
            ["content-length-range", 1, max_size_bytes],
        ],
    }
    policy_b64 = base64.b64encode(
        json.dumps(policy, separators=(",", ":")).encode("utf-8")
    ).decode("ascii")
    return policy_b64, sign_policy(policy_b64, secret), expires_at


def verify_upload_policy(
    *,
    policy_b64: str,
    signature: str,
    fields: dict[str, str],
    secret: str,
    file_size: int | None = None,
) -> tuple[int, int]:
    """Validate a signed policy and return its allowed ``(min, max)`` size."""
    expected_signature = sign_policy(policy_b64, secret)
    if not hmac.compare_digest(expected_signature, signature):
        raise UploadPolicyError("Invalid upload signature")

    try:
        policy_raw = base64.b64decode(policy_b64.encode("ascii"), validate=True)
        policy = json.loads(policy_raw.decode("utf-8"))
    except (binascii.Error, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise UploadPolicyError("Malformed upload policy") from exc

    if not isinstance(policy, dict):
        raise UploadPolicyError("Malformed upload policy")

    expiration_raw = policy.get("expiration")
    if not isinstance(expiration_raw, str):
        raise UploadPolicyError("Upload policy is missing an expiration")
    try:
        expires_at = datetime.strptime(expiration_raw, _POLICY_TIME_FORMAT).replace(
            tzinfo=timezone.utc
        )
    except ValueError as exc:
        raise UploadPolicyError("Upload policy has an invalid expiration") from exc
    if datetime.now(timezone.utc) > expires_at:
        raise UploadPolicyError("Upload policy has expired")

    min_size, max_size = 0, 2**63 - 1
    conditions = policy.get("conditions")
    if not isinstance(conditions, list):
        raise UploadPolicyError("Upload policy is missing conditions")

    for condition in conditions:
        if isinstance(condition, dict):
            for field_name, expected_value in condition.items():
                if fields.get(field_name) != expected_value:
                    raise UploadPolicyError(
                        f"Form field '{field_name}' does not match the upload policy"
                    )
        elif isinstance(condition, list) and condition:
            operator = condition[0]
            if operator == "content-length-range" and len(condition) == 3:
                try:
                    min_size, max_size = int(condition[1]), int(condition[2])
                except (TypeError, ValueError) as exc:
                    raise UploadPolicyError(
                        "Upload policy has an invalid size range"
                    ) from exc
            elif operator == "starts-with" and len(condition) == 3:
                field_name = str(condition[1]).lstrip("$")
                prefix = str(condition[2])
                if not fields.get(field_name, "").startswith(prefix):
                    raise UploadPolicyError(
                        f"Form field '{field_name}' does not match the upload policy"
                    )
            else:
                raise UploadPolicyError("Unsupported upload policy condition")
        else:
            raise UploadPolicyError("Unsupported upload policy condition")

    if file_size is not None and not (min_size <= file_size <= max_size):
        raise UploadPolicyError("Uploaded file size is outside the allowed range")

    return min_size, max_size
