"""Application configuration using Pydantic Settings."""

from functools import lru_cache

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Application settings loaded from environment variables.

    ``.env`` at the project root is used for local development. Production
    should inject these via real environment variables and never commit
    secrets to Git.
    """

    APP_NAME: str = "Taiwan Tourism AI Agent"
    APP_VERSION: str = "1.0.0"
    ENVIRONMENT: str = "development"
    DEBUG: bool = False

    DATABASE_URL: str = "sqlite:///./data/app.db"

    # LLM / Agent (Kilo gateway)
    KILO_API_KEY: str = ""
    KILO_BASE_URL: str = "https://ai-gateway.kilo.ai/api/v1"
    LLM_MODEL: str = "kilo-auto/free"
    MAX_AGENT_RETRIES: int = 2

    # External services
    OPEN_METEO_BASE_URL: str = "https://api.open-meteo.com"
    OSRM_BASE_URL: str = "https://router.project-osrm.org"
    REQUEST_TIMEOUT: int = 15

    model_config = {
        "env_file": ".env",
        "env_file_encoding": "utf-8",
        "extra": "ignore",
    }


@lru_cache
def get_settings() -> Settings:
    """Cached settings singleton."""
    return Settings()


settings = get_settings()
