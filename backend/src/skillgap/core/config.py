from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

MAX_KNOWN_SKILLS = 100


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=("../.env", ".env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        env_ignore_empty=True,
        extra="ignore",
    )

    app_name: str = "Temporal Skills Engine"
    environment: str = "development"
    debug: bool = False
    api_v1_prefix: str = "/api/v1"
    database_url: str = (
        "postgresql+psycopg://skillgap:change-me-for-local-development@localhost:5432/skillgap"
    )
    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:5173", "http://127.0.0.1:5173"]
    )
    annotation_review_enabled: bool = False
    extraction_workflow_enabled: bool = False
    clerk_secret_key: str | None = None
    clerk_jwt_key: str | None = None
    clerk_authorized_parties: list[str] = Field(
        default_factory=lambda: ["http://localhost:5173", "http://127.0.0.1:5173"]
    )
    admin_clerk_user_ids: list[str] = Field(default_factory=list)
    model_cache_root: Path = Field(
        default_factory=lambda: Path(__file__).resolve().parents[4] / "models/artifacts/huggingface"
    )
    annotation_data_root: Path = Field(
        default_factory=lambda: Path(__file__).resolve().parents[4] / "data"
    )
    candidate_discovery_id: str | None = None
    market_presentation_batch_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    skill_taxonomy_file: Path | None = None
    # The fine-tuned GLiNER folder run on uploaded CVs; unset keeps CV reading dictionary-only.
    # The threshold is fixed on the development sample before the test run.
    cv_model_path: Path | None = None
    cv_model_threshold: float = 0.5
    cv_model_timeout_seconds: float = 8.0

    @field_validator("cv_model_path", mode="before")
    @classmethod
    def _blank_model_path_is_off(cls, value: object) -> object:
        # Compose passes an empty string when no model is configured; that means "off", not ".".
        return None if isinstance(value, str) and not value.strip() else value
    skill_test_sample_id: str = "5e1003fe71add33dafb0411172828e76fd9816dcbafdd71c372f854b8d66ecdd"
    skill_test_taxonomy_file: Path | None = None
    # Who words trend explanations: "template" (no model), "ollama", "anthropic" or "groq".
    # Every rewrite is checked against the data; failures fall back to the template.
    explanation_writer: Literal["template", "ollama", "anthropic", "groq"] = "template"
    explanation_model: str | None = None
    # A local model can take a minute to load on first use.
    explanation_timeout_seconds: float = 120
    ollama_base_url: str = "http://localhost:11434"
    anthropic_api_key: SecretStr | None = None


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
