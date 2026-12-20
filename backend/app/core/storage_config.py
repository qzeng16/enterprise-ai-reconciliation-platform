from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.config import PROJECT_ROOT


class StorageSettings(BaseSettings):
    storage_backend: Literal["local", "s3"] = "local"
    storage_root: Path = PROJECT_ROOT / "storage" / "documents"
    s3_bucket: str | None = None
    s3_prefix: str = "documents"
    s3_region: str | None = None

    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


storage_settings = StorageSettings()
