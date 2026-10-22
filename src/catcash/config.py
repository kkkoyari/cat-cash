import re
from functools import lru_cache

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

SCHEMA_RE = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")

_ENV = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")


class DatabaseSettings(BaseSettings):
    """Только подключение к БД — для Alembic и тестов, которым не нужен токен бота."""

    model_config = _ENV

    database_url: str
    # Схема Postgres бота. На общем сервере у каждого бота своя схема и свой пользователь.
    db_schema: str = "public"

    @field_validator("db_schema")
    @classmethod
    def _check_schema(cls, value: str) -> str:
        if not SCHEMA_RE.match(value):
            raise ValueError("DB_SCHEMA: только строчные латинские буквы, цифры и _")
        return value


class Settings(DatabaseSettings):
    bot_token: SecretStr
    gemini_api_key: SecretStr = SecretStr("")
    gemini_model: str = "gemini-3.1-flash-lite"
    gemini_model_questions: str = "gemini-3.1-flash-lite"
    # Модель для повторной попытки, если основная не ответила (перегрузка, лимиты); "" — та же.
    gemini_model_fallback: str = "gemini-3.5-flash"
    llm_timeout_seconds: float = 15
    llm_max_concurrency: int = 4
    llm_retry_max_attempts: int = 12
    # Защита от спама: не больше N сообщений на разбор от человека за окно; 0 — без лимита.
    rate_limit_messages: int = 10
    rate_limit_window_seconds: int = 60
    fx_api_url: str = "https://open.er-api.com/v6/latest/USD"
    default_currency: str = "RUB"
    default_timezone: str = "Europe/Moscow"
    backup_dir: str = "/backups"
    backup_keep_days: int = 14
    log_level: str = "INFO"


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
