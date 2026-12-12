from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

_BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=_BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    jwt_secret: str = "dev-jwt-secret-change-me-0123456789abcdef"
    jwt_algorithm: str = "HS256"

    public_base_url: str = ""

    upload_signing_secret: str = "dev-upload-signing-secret-change-me-0123456789abcdef"
    upload_policy_ttl_seconds: int = 900
    max_upload_size_bytes: int = 50 * 1024 * 1024
    max_files_per_request: int = 50

    storage_backend: str = "local"
    local_storage_path: str = "uploads"
    s3_bucket: str = ""

    celery_broker_url: str = "redis://localhost:6379/0"
    llm_model: str = ""

    cors_origins: str = "*"

    db_host: str = "localhost"
    db_port: int = 5432
    db_name: str = "alpha_cen"
    db_username: str = "alpha"
    db_password: str = "alpha"

    @property
    def local_storage_root(self) -> Path:
        path = Path(self.local_storage_path)
        if not path.is_absolute():
            path = _BACKEND_DIR / path
        return path

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
