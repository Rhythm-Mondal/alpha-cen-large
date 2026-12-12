"""End-to-end smoke test against a running server.

Start the server first, then run:
    python scripts/smoke_test.py --base-url http://127.0.0.1:8099
"""

from __future__ import annotations

import argparse
import base64
import json
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import jwt

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

from app.config import get_settings  # noqa: E402
from app.signing import sign_policy  # noqa: E402


def check(
    condition: bool, message: str, response: httpx.Response | None = None
) -> None:
    if condition:
        print(f"PASS  {message}")
        return
    detail = ""
    if response is not None:
        detail = f" (status={response.status_code}, body={response.text[:500]})"
    raise SystemExit(f"FAIL  {message}{detail}")


def mint_token() -> str:
    settings = get_settings()
    now = int(time.time())
    return jwt.encode(
        {"sub": "smoke-test", "iat": now, "exp": now + 3600},
        settings.jwt_secret,
        algorithm=settings.jwt_algorithm,
    )


def wait_for_health(client: httpx.Client) -> None:
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        try:
            if client.get("/health").status_code == 200:
                return
        except httpx.TransportError:
            pass
        time.sleep(0.25)
    raise SystemExit("FAIL  server did not become healthy within 20 seconds")


def signed_policy(key: str, *, expires_at: datetime, max_size: int) -> dict[str, str]:
    settings = get_settings()
    policy = {
        "expiration": expires_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "conditions": [{"key": key}, ["content-length-range", 1, max_size]],
    }
    policy_b64 = base64.b64encode(
        json.dumps(policy, separators=(",", ":")).encode("utf-8")
    ).decode("ascii")
    return {
        "key": key,
        "policy": policy_b64,
        "signature": sign_policy(policy_b64, settings.upload_signing_secret),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run API smoke tests.")
    parser.add_argument("--base-url", default="http://127.0.0.1:8099")
    args = parser.parse_args()

    settings = get_settings()
    auth = {"Authorization": f"Bearer {mint_token()}"}

    with httpx.Client(base_url=args.base_url, timeout=15) as client:
        wait_for_health(client)
        check(client.get("/health").status_code == 200, "GET /health is public")

        response = client.get("/api/v1/files")
        check(response.status_code == 401, "files list rejects a missing JWT", response)

        response = client.get(
            "/api/v1/files", headers={"Authorization": "Bearer not-a-token"}
        )
        check(response.status_code == 401, "files list rejects a bad JWT", response)

        payload = {
            "files": [
                {"filename": "report.pdf", "content_type": "application/pdf", "size": 20},
                {"filename": "notes.txt"},
            ]
        }
        response = client.post(
            "/api/v1/files/upload-request", json=payload, headers=auth
        )
        check(
            response.status_code == 201,
            "upload-request creates descriptors",
            response,
        )
        descriptors = response.json()["uploads"]
        check(len(descriptors) == 2, "upload-request returns one descriptor per file")

        for index, descriptor in enumerate(descriptors, start=1):
            fields = descriptor["upload"]["fields"]
            upload_url = descriptor["upload"]["url"]
            key = fields["key"]

            check(
                set(fields) == {"key", "policy", "signature"},
                f"descriptor {index} exposes key/policy/signature",
            )
            check(
                descriptor["upload"]["method"] == "POST",
                f"descriptor {index} uses POST",
            )

            tampered = dict(fields, signature="0" * 64)
            response = client.post(
                upload_url, data=tampered, files={"file": ("x.bin", b"hello")}
            )
            check(
                response.status_code == 403,
                f"upload {index} rejects a bad signature",
                response,
            )

            expired = signed_policy(
                key,
                expires_at=datetime.now(timezone.utc) - timedelta(minutes=5),
                max_size=settings.max_upload_size_bytes,
            )
            response = client.post(
                upload_url, data=expired, files={"file": ("x.bin", b"hello")}
            )
            check(
                response.status_code == 403,
                f"upload {index} rejects an expired policy",
                response,
            )

            oversize = signed_policy(
                key,
                expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
                max_size=5,
            )
            response = client.post(
                upload_url,
                data=oversize,
                files={"file": ("x.bin", b"larger than five bytes")},
            )
            check(
                response.status_code == 413,
                f"upload {index} enforces the policy size range",
                response,
            )

            content = (
                b"%PDF-1.4 smoke test"
                if descriptor["filename"].endswith(".pdf")
                else b"smoke test"
            )
            response = client.post(
                upload_url,
                data=fields,
                files={"file": (descriptor["filename"], content)},
            )
            check(
                response.status_code == 204,
                f"upload {index} succeeds with a valid signed policy",
                response,
            )

            response = client.post(
                upload_url,
                data=fields,
                files={"file": (descriptor["filename"], content)},
            )
            check(
                response.status_code == 409,
                f"upload {index} rejects a replay",
                response,
            )

        response = client.get("/api/v1/files", headers=auth)
        check(response.status_code == 200, "files list is available", response)
        listing = response.json()
        check(listing["total"] == 2, "files list reports both uploads")
        check(
            all(item["status"] == "uploaded" for item in listing["items"]),
            "uploads are marked uploaded",
        )

        response = client.get(
            "/api/v1/files", params={"search": "report"}, headers=auth
        )
        check(
            response.status_code == 200 and response.json()["total"] == 1,
            "filename search filters the list",
            response,
        )

        first_id = descriptors[0]["file_id"]
        response = client.get(f"/api/v1/files/{first_id}/status", headers=auth)
        check(
            response.status_code == 200
            and response.json()["status"] == "uploaded",
            "status endpoint reports uploaded",
            response,
        )

        response = client.post(f"/api/v1/files/{first_id}/reprocess", headers=auth)
        check(
            response.status_code == 200 and response.json()["status"] == "queued",
            "reprocess requeues the file",
            response,
        )

        response = client.get(f"/api/v1/files/{first_id}/extracted-info", headers=auth)
        check(
            response.status_code == 409,
            "extracted-info is unavailable before processing",
            response,
        )

        response = client.patch(
            f"/api/v1/files/{first_id}/extracted-info",
            json={"summary": "manual"},
            headers=auth,
        )
        check(
            response.status_code == 409,
            "extracted-info cannot be patched before processing",
            response,
        )

        response = client.post(
            "/api/v1/files/upload-request", json={"files": []}, headers=auth
        )
        check(
            response.status_code == 422,
            "upload-request requires at least one file",
            response,
        )

        response = client.get(f"/api/v1/files/{'0' * 32}/status", headers=auth)
        check(response.status_code == 404, "unknown file ids return 404", response)

    print("\nAll smoke checks passed.")


if __name__ == "__main__":
    main()
