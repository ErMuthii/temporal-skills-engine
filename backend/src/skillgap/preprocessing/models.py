"""Versioned schemas used by the vacancy-splitting stage."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class StagedEmailAlertInput(BaseModel):
    """Validated representation of the email-alert/v1 staging schema."""

    model_config = ConfigDict(extra="ignore", strict=True)

    schema_version: Literal["email-alert/v1"]
    message_key: str
    sent_at: str | None
    subject: str
    sender_domain: str | None
    text: str
    links: list[str]
    content_hash: str
    source_message_index: int
    truncated: bool
    warnings: list[str]


class VacancyCandidate(BaseModel):
    """One proposed vacancy segment that is not yet a canonical job posting."""

    model_config = ConfigDict(extra="forbid", strict=True)

    schema_version: Literal["vacancy-candidate/v2"] = "vacancy-candidate/v2"
    candidate_key: str
    source_message_key: str
    source_message_index: int
    source_sent_at: str | None
    source_subject: str
    vacancy_ordinal: int = Field(ge=1)
    source_start_line: int = Field(ge=1)
    source_end_line: int = Field(ge=1)
    title_candidate: str | None
    description_text: str
    source_links: list[str]
    text_hash: str
    split_method: str
    confidence: float = Field(ge=0.0, le=1.0)
    requires_review: bool
    warnings: list[str]


class QuarantineRecord(BaseModel):
    """A source reference excluded from downstream processing."""

    model_config = ConfigDict(extra="forbid", strict=True)

    schema_version: Literal["quarantine-record/v1"] = "quarantine-record/v1"
    source_line_number: int = Field(ge=1)
    source_message_key: str | None
    source_message_index: int | None
    source_sent_at: str | None
    source_subject: str | None
    reason_codes: list[str]
    recovery_action: str


class ReviewIssue(BaseModel):
    """A deterministic review-queue entry for an ambiguous vacancy candidate."""

    model_config = ConfigDict(extra="forbid", strict=True)

    schema_version: Literal["review-issue/v1"] = "review-issue/v1"
    issue_key: str
    source_message_key: str
    candidate_key: str
    reason_codes: list[str]
