from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=("../.env", ".env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = "Temporal Skills Engine"
    environment: str = "development"
    debug: bool = False
    api_v1_prefix: str = "/api/v1"
    database_url: str = (
        "postgresql+psycopg://skillgap:change-me-for-local-development@localhost:5432/skillgap"
    )
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:5173"])
    annotation_review_enabled: bool = False
    extraction_workflow_enabled: bool = False
    model_cache_root: Path = Field(
        default_factory=lambda: Path(__file__).resolve().parents[4] / "models/artifacts/huggingface"
    )
    annotation_data_root: Path = Field(
        default_factory=lambda: Path(__file__).resolve().parents[4] / "data"
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
