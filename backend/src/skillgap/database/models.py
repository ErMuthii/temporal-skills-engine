"""Application records: verified sources and unverified, versioned predictions."""

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from skillgap.database.base import Base


class SourceRecord(Base):
    __tablename__ = "source_records"
    message_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    content_hash: Mapped[str] = mapped_column(String(64))
    message_index: Mapped[int] = mapped_column(Integer)
    observed_at: Mapped[str | None] = mapped_column(String(64))
    partition: Mapped[str] = mapped_column(String(20))
    __table_args__ = (CheckConstraint("partition IN ('development', 'train_pool')"),)


class Vacancy(Base):
    __tablename__ = "vacancies"
    vacancy_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    source_message_key: Mapped[str] = mapped_column(ForeignKey("source_records.message_key"))
    title: Mapped[str] = mapped_column(Text)
    description_text: Mapped[str] = mapped_column(Text)
    source_text_hash: Mapped[str] = mapped_column(String(64))
    partition: Mapped[str] = mapped_column(String(20), index=True)
    tech_relevance: Mapped[str] = mapped_column(String(10), index=True)
    exact_duplicate_of: Mapped[str | None] = mapped_column(String(64))
    canonical: Mapped[dict[str, Any]] = mapped_column(JSON)
    dataset_sha256: Mapped[str] = mapped_column(String(64))
    __table_args__ = (CheckConstraint("partition IN ('development', 'train_pool')"),)


class Skill(Base):
    __tablename__ = "skills"
    taxonomy_version: Mapped[str] = mapped_column(String(40), primary_key=True)
    skill_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(100))
    aliases: Mapped[list[str]] = mapped_column(JSON)


class ExtractionRun(Base):
    __tablename__ = "extraction_runs"
    run_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    vacancy_key: Mapped[str] = mapped_column(ForeignKey("vacancies.vacancy_key"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    method: Mapped[str] = mapped_column(String(20))
    source_text_hash: Mapped[str] = mapped_column(String(64))
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    __table_args__ = (CheckConstraint("method IN ('dictionary', 'gliner', 'hybrid')"),)


class SkillMention(Base):
    __tablename__ = "extracted_skill_mentions"
    mention_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("extraction_runs.run_id"), index=True)
    start_char: Mapped[int] = mapped_column(Integer)
    end_char: Mapped[int] = mapped_column(Integer)
    surface: Mapped[str] = mapped_column(Text)
    skill_id: Mapped[str | None] = mapped_column(String(100))
    taxonomy_version: Mapped[str] = mapped_column(String(40))
    model_score: Mapped[float | None] = mapped_column(Float)
    prediction: Mapped[dict[str, Any]] = mapped_column(JSON)
    __table_args__ = (
        CheckConstraint("start_char >= 0 AND end_char > start_char"),
        ForeignKeyConstraint(
            ["taxonomy_version", "skill_id"],
            ["skills.taxonomy_version", "skills.skill_id"],
            name="fk_mention_versioned_skill",
        ),
    )
