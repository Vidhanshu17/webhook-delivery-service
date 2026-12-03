from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg2://webhook:webhook@localhost:5432/webhooks"
    redis_url: str = "redis://localhost:6379/0"

    allow_private_ips: bool = False
    default_max_attempts: int = 5
    backoff_base_seconds: int = 5
    backoff_max_seconds: int = 300
    http_timeout_seconds: float = 10.0
    stale_pending_seconds: int = 60


@lru_cache
def get_settings() -> Settings:
    return Settings()
