"""Central, environment-driven configuration for the container."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from the environment and an optional .env file."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    service_name: str = "dynatrace-assistant"
    log_level: str = "INFO"
    database_url: str

    gemini_model: str = "gemini-2.5-flash"
    mcp_base_url: str = "http://localhost:3000/mcp"
    mcp_rate_limit_max_calls: int = 20
    mcp_rate_limit_window_seconds: float = 20.0


@lru_cache
def get_settings() -> Settings:
    """Return a process-wide cached Settings instance to avoid re-reading the environment."""
    return Settings()  # type: ignore[call-arg]
