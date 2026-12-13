import pytest
from pydantic import ValidationError

from app.core.config import Settings


def test_settings_defaults() -> None:
    """Default settings load cleanly with expected defaults."""
    settings = Settings()
    assert settings.app_name == "Nexus Agents"
    assert settings.api_v1_prefix == "/api/v1"
    assert settings.cors_origin_list == ["http://localhost:3000"]


def test_settings_invalid_provider_rejected() -> None:
    """Invalid LLM provider raises a Pydantic ValidationError."""
    with pytest.raises(ValidationError):
        Settings(llm_provider="unknown_provider")  # type: ignore[arg-type]


def test_settings_invalid_relevance_score_rejected() -> None:
    """Relevance score outside [0.0, 1.0] raises ValidationError."""
    with pytest.raises(ValidationError):
        Settings(knowledge_min_relevance_score=1.5)
