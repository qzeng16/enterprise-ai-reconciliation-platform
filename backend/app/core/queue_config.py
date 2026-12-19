from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.config import PROJECT_ROOT


class QueueSettings(BaseSettings):
    redis_url: str = "redis://127.0.0.1:6380/0"
    queue_name: str = "reconciliation.jobs"
    job_max_attempts: int = Field(default=3, ge=1, le=10)
    job_retry_base_seconds: int = Field(default=5, ge=1, le=60)
    job_poll_seconds: int = Field(default=5, ge=1, le=60)

    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env", env_file_encoding="utf-8", extra="ignore"
    )


queue_settings = QueueSettings()
# The lease outlives the worker hard limit; broker visibility outlives both.
TASK_HARD_LIMIT = 240
LEASE_SECONDS = 300
VISIBILITY_SECONDS = 600
DISPATCH_LEASE_SECONDS = 60
