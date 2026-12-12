"""Mint a development JWT for calling the API.

Usage:
    python scripts/mint_token.py --sub dev-user --expires-minutes 60
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

import jwt  # noqa: E402

from app.config import get_settings  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Mint a development JWT.")
    parser.add_argument("--sub", default="dev-user", help="Subject claim")
    parser.add_argument(
        "--expires-minutes", type=int, default=60, help="Token lifetime in minutes"
    )
    args = parser.parse_args()

    settings = get_settings()
    now = int(time.time())
    payload = {
        "sub": args.sub,
        "iat": now,
        "exp": now + args.expires_minutes * 60,
    }
    print(jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm))


if __name__ == "__main__":
    main()
