from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.config import PROJECT_ROOT


class AuthSettings(BaseSettings):
    jwt_secret: SecretStr | None = None
    jwt_access_minutes: int = Field(default=30, ge=5, le=60)

    model_config = SettingsConfigDict(
        env_file=(PROJECT_ROOT / ".env", PROJECT_ROOT / ".env.auth"),
        env_file_encoding="utf-8",
        extra="ignore",
    )


auth_settings = AuthSettings()


def get_auth_settings() -> AuthSettings:
    return auth_settings
