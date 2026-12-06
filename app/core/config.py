from functools import lru_cache
import logging

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)


class Settings(BaseSettings):
    """Application settings validated from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # App
    app_env: str = Field(default="development")
    base_url: str = Field(default="http://localhost:8000")
    port: int = Field(default=8000, ge=1, le=65535)

    # Database
    postgres_user: str = Field(default="ruc_mcp")
    postgres_password: SecretStr = Field(min_length=1)
    postgres_db: str = Field(default="ruc_mcp_demo")
    database_url: str = Field(min_length=1)

    # Security / OAuth 2.1
    jwt_secret_key: SecretStr = Field(min_length=1)
    jwt_algorithm: str = Field(default="HS256")
    jwt_expire_minutes: int = Field(default=240, ge=1)

    # Demo Seed Users
    seed_viewer_password: SecretStr = Field(min_length=1)
    seed_operator_password: SecretStr = Field(min_length=1)
    seed_admin_password: SecretStr = Field(min_length=1)

    @field_validator("base_url")
    @classmethod
    def normalize_base_url(cls, value: str) -> str:
        """Remove trailing slashes so derived OAuth and MCP URLs stay canonical."""
        cleaned = value.strip().rstrip("/")
        if not cleaned.startswith(("http://", "https://")):
            raise ValueError("BASE_URL must start with http:// or https://")
        return cleaned

    @field_validator("database_url", mode="before")
    @classmethod
    def normalize_database_url(cls, value: str) -> str:
        """Normalize Railway postgresql:// or postgres:// URLs for asyncpg."""
        if not isinstance(value, str):
            raise ValueError("DATABASE_URL must be a string")
        cleaned = value.strip()
        if cleaned.startswith("postgres://"):
            cleaned = "postgresql+asyncpg://" + cleaned.removeprefix("postgres://")
        elif cleaned.startswith("postgresql://"):
            cleaned = "postgresql+asyncpg://" + cleaned.removeprefix("postgresql://")
        if not cleaned.startswith("postgresql+asyncpg://"):
            raise ValueError(
                "DATABASE_URL must use postgresql+asyncpg://, postgresql://, or postgres://"
            )
        return cleaned

    @field_validator("jwt_secret_key")
    @classmethod
    def warn_short_jwt_secret(cls, value: SecretStr) -> SecretStr:
        """Warn when JWT secret is shorter than recommended 32 characters."""
        if len(value.get_secret_value()) < 32:
            logger.warning("JWT_SECRET_KEY is shorter than 32 characters; use a stronger secret.")
        return value


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
