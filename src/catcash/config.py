from functools import lru_cache

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

_ENV = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")


class DatabaseSettings(BaseSettings):
    """Только подключение к БД — для Alembic и тестов, которым не нужен токен бота."""

    model_config = _ENV

    database_url: str


class Settings(DatabaseSettings):
    bot_token: SecretStr
    gemini_api_key: SecretStr = SecretStr("")
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_model_questions: str = "gemini-3.6-flash"
    llm_timeout_seconds: float = 5
    llm_max_concurrency: int = 4
    llm_retry_max_attempts: int = 12
    fx_api_url: str = "https://open.er-api.com/v6/latest/USD"
    default_currency: str = "RUB"
    default_timezone: str = "Europe/Moscow"
    backup_dir: str = "/backups"
    backup_keep_days: int = 14
    log_level: str = "INFO"


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
