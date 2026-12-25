from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application configuration loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Application
    app_name: str = "Nexus Agents"
    app_env: Literal["development", "staging", "production", "test"] = "development"
    debug: bool = False
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    log_format: Literal["console", "json"] = "console"
    api_v1_prefix: str = "/api/v1"
    cors_origins: str = "http://localhost:3000"

    # Database
    database_url: str = Field(
        default="postgresql+asyncpg://nexus:change-me-in-env@localhost:5432/nexus_agents",
        description="Async SQLAlchemy database URL",
    )
    db_echo: bool = False
    db_pool_size: int = 5
    db_max_overflow: int = 10

    # Redis (Optional)
    redis_enabled: bool = False
    redis_url: str = "redis://localhost:6379/0"

    # Security
    jwt_secret_key: str = "change-me-to-a-long-random-secret-key"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60
    require_separation_of_duties: bool = True

    # LLM Gateway
    llm_provider: Literal["ollama", "openai_compatible"] = "ollama"
    llm_timeout_seconds: int = Field(default=60, ge=1, le=600)
    llm_max_retries: int = Field(default=2, ge=0, le=5)
    ollama_base_url: str = "http://localhost:11434"
    ollama_model_reasoning: str = "llama3.1:8b"
    ollama_model_fast: str = "llama3.1:8b"
    llm_base_url: str = "https://api.openai.com/v1"
    llm_api_key: str = ""
    llm_model_reasoning: str = "gpt-4o"
    llm_model_fast: str = "gpt-4o-mini"

    # Nexus Knowledge
    nexus_knowledge_base_url: str = "http://localhost:8001"
    nexus_knowledge_api_key: str = ""
    nexus_knowledge_timeout_seconds: int = Field(default=15, ge=1, le=120)
    knowledge_min_relevance_score: float = Field(default=0.35, ge=0.0, le=1.0)

    # Observability
    langfuse_enabled: bool = False
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""
    langfuse_host: str = "https://cloud.langfuse.com"

    # External Action Integrations
    email_provider: Literal["disabled", "smtp", "webhook"] = "disabled"
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_use_tls: bool = True
    email_from: str = "noreply@nexus-agents.local"
    email_webhook_url: str = ""
    ticket_provider: Literal["disabled", "webhook"] = "disabled"
    ticket_webhook_url: str = ""
    action_timeout_seconds: float = Field(default=15.0, ge=1.0, le=120.0)

    @field_validator("cors_origins")
    @classmethod
    def validate_cors_origins(cls, value: str) -> str:
        return value.strip()

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()
