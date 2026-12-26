"""Application configuration loaded from environment variables."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Central configuration object for the TempEye FastAPI backend."""

    APP_NAME: str = "TempEye Backend API"
    APP_VERSION: str = "0.5.0"
    DEBUG: bool = True

    DATABASE_URL: str = (
        "postgresql+asyncpg://tempeye:tempeye_secret@localhost:5433/tempeye_db"
    )

    SECRET_KEY: str = "dev-only-secret-key-replace-in-production-32bytes"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7

    DEFAULT_LANGUAGE: str = "uk"
    DEFAULT_TIMEZONE: str = "Europe/Kyiv"

    # LLM Integration (MF-10)
    LLM_PROVIDER: str = "auto"
    GEMINI_API_KEY: str | None = None
    GEMINI_MODEL: str = "gemini-2.5-flash"
    HUGGINGFACE_API_KEY: str | None = None
    HUGGINGFACE_MODEL: str = "mistralai/Mistral-7B-Instruct-v0.3"
    LLM_TIMEOUT_SECONDS: float = 15.0

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance to avoid repeated .env parsing."""
    return Settings()
