"""Versioned contracts for the human-reviewed evaluation set."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class SampleItem(BaseModel):
    """A source reference selected for review; no message text is copied."""

    model_config = ConfigDict(extra="forbid", strict=True)

    schema_version: Literal["annotation-sample/v1"] = "annotation-sample/v1"
    message_key: str
    source_content_hash: str
    source_message_index: int = Field(ge=1)
    source_year: str
    stratum: Literal["explicit_multi", "explicit_single", "fallback"]
    predicted_count: int = Field(ge=0)


class VacancyLabel(BaseModel):
    """A human-identified role and its inclusive source-text line range."""

    model_config = ConfigDict(extra="forbid", strict=True)

    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)
    title: str = Field(min_length=1)
    tech_relevance: Literal["yes", "no", "unclear"]
    market_scope: Literal["kenya", "remote_eligible", "outside_kenya", "unclear"]
    market_scope_basis: Literal[
        "explicit_in_role", "explicit_in_alert", "source_curation", "unknown", "legacy_unspecified"
    ] = "legacy_unspecified"
    posting_date: date | None = None
    posting_date_basis: Literal["explicit_in_alert", "unknown"] = "unknown"

    @model_validator(mode="after")
    def check_range_and_date(self) -> VacancyLabel:
        if self.end_line < self.start_line:
            raise ValueError("end_line must not precede start_line")
        if (self.posting_date is None) != (self.posting_date_basis == "unknown"):
            raise ValueError("posting_date and posting_date_basis must agree")
        if self.market_scope == "unclear" and self.market_scope_basis not in {
            "unknown",
            "legacy_unspecified",
        }:
            raise ValueError("unclear market scope needs unknown evidence basis")
        if self.market_scope != "unclear" and self.market_scope_basis == "unknown":
            raise ValueError("a known market scope needs a stated evidence basis")
        if self.market_scope_basis == "source_curation" and self.market_scope != "kenya":
            raise ValueError("source curation only supports Kenyan relevance")
        return self


class AlertAnnotation(BaseModel):
    """One completed human judgement for a sampled alert."""

    model_config = ConfigDict(extra="forbid", strict=True)

    schema_version: Literal["alert-annotation/v1"] = "alert-annotation/v1"
    message_key: str
    source_content_hash: str
    annotated_at: str
    decision: Literal["job_alert", "not_job", "unclear", "deferred"]
    vacancies: list[VacancyLabel]
    review_method: Literal["manual", "assisted"] = "manual"
    boundary_proposal_version: str | None = None

    @model_validator(mode="after")
    def check_decision_and_spans(self) -> AlertAnnotation:
        if (self.review_method == "assisted") != bool(self.boundary_proposal_version):
            raise ValueError("Assisted boundary review needs a proposal version")
        if self.decision == "job_alert" and not self.vacancies:
            raise ValueError("job_alert requires at least one vacancy")
        if self.decision != "job_alert" and self.vacancies:
            raise ValueError("only job_alert may contain vacancies")
        previous_end = 0
        for vacancy in self.vacancies:
            if vacancy.start_line <= previous_end:
                raise ValueError("vacancy line ranges must be ordered and non-overlapping")
            previous_end = vacancy.end_line
        return self
