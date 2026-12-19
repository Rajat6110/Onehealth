"""Application settings, read from environment variables (see .env.example)."""
from functools import lru_cache

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "OneHealth Sentinel"
    environment: str = "development"
    database_url: str = "postgresql+psycopg://sentinel:sentinel@localhost:5432/sentinel"
    redis_url: str | None = "redis://localhost:6379/0"
    # When false, background jobs run inline in the API process.
    worker_enabled: bool = False

    jwt_secret: str = Field(default="dev-only-insecure-jwt-secret-change-me-in-env", min_length=32)
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 60 * 8

    cors_origins: str = "http://localhost:3000"
    max_upload_mb: int = 20
    rate_limit_per_minute: int = 30

    # LLM provider: offline | gemini | openrouter. Keys are never hard-coded.
    llm_provider: str = "offline"
    llm_fallback_provider: str = "offline"
    llm_model: str | None = None
    llm_timeout_seconds: float = 45.0
    llm_max_retries: int = 2
    gemini_api_key: str | None = None
    openrouter_api_key: str | None = None
    openrouter_base_url: str = "https://openrouter.ai/api/v1"

    socrata_app_token: str | None = None
    cdc_base_url: str = "https://data.cdc.gov"

    # Privacy: aggregated clinical counts below this are suppressed.
    min_group_size: int = 5

    seed_demo_data: bool = True
    # Load the synthetic demonstration scenario in a background thread after the API starts (single-container demos).
    demo_autoload: bool = False
    demo_password: str | None = None

    @model_validator(mode="after")
    def _no_dev_secrets_in_production(self) -> "Settings":
        # Demo accounts are already skipped in production unless DEMO_PASSWORD is set (see services/seed.py).
        weak = self.jwt_secret.startswith(("dev-only-insecure", "replace-with-"))
        if self.environment.lower() == "production" and weak:
            raise ValueError("JWT_SECRET must be set to a private value when ENVIRONMENT=production")
        return self

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
