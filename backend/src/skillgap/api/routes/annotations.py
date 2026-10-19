"""Opt-in, development-only HTTP adapter for private human review."""

from __future__ import annotations

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, model_validator

from skillgap.annotation.models import VacancyLabel
from skillgap.annotation.repository import InvalidAnnotation, ReviewRepository, ReviewStratum
from skillgap.api.auth import require_admin
from skillgap.core.config import settings


def require_review_enabled() -> None:
    if settings.environment != "development" or not settings.annotation_review_enabled:
        raise HTTPException(status_code=404, detail="Local review is unavailable")


router = APIRouter(
    prefix="/annotations",
    tags=["local annotation"],
    dependencies=[Depends(require_review_enabled), Depends(require_admin)],
)


def get_review_repository(
    queue: Literal["development", "train_pool"] = "development",
) -> ReviewRepository:
    return ReviewRepository(settings.annotation_data_root, queue=queue)


ReviewAccess = Annotated[None, Depends(require_review_enabled)]
Repository = Annotated[ReviewRepository, Depends(get_review_repository)]


class VacancyInput(BaseModel):
    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)
    title: str = Field(min_length=1)
    tech_relevance: Literal["yes", "no", "unclear"]
    market_scope: Literal["kenya", "remote_eligible", "outside_kenya", "unclear"]
    market_scope_basis: Literal[
        "explicit_in_role", "explicit_in_alert", "source_curation", "unknown"
    ]
    posting_date: date | None = None

    @model_validator(mode="after")
    def validate_span_and_title(self) -> VacancyInput:
        if self.end_line < self.start_line:
            raise ValueError("Last source line must not precede first source line")
        if not self.title.strip():
            raise ValueError("Role title cannot be blank")
        if self.market_scope == "unclear" and self.market_scope_basis != "unknown":
            raise ValueError("Unclear scope needs unknown evidence basis")
        if self.market_scope != "unclear" and self.market_scope_basis == "unknown":
            raise ValueError("Choose the evidence for a known market scope")
        if self.market_scope_basis == "source_curation" and self.market_scope != "kenya":
            raise ValueError("Source curation only supports Kenyan relevance")
        return self


class LabelInput(BaseModel):
    decision: Literal["job_alert", "not_job", "unclear", "deferred"]
    vacancies: list[VacancyInput] = Field(default_factory=list)
    review_method: Literal["manual", "assisted"] = "manual"
    boundary_proposal_version: str | None = None
    boundaries_confirmed: bool = False

    @model_validator(mode="after")
    def validate_decision(self) -> LabelInput:
        if (self.review_method == "assisted") != bool(self.boundary_proposal_version):
            raise ValueError("Assisted boundary review needs a proposal version")
        if (self.decision == "job_alert") != bool(self.vacancies):
            raise ValueError("Job alerts need at least one role; other decisions need none")
        previous_end = 0
        for vacancy in self.vacancies:
            if vacancy.start_line <= previous_end:
                raise ValueError("Role line ranges must be ordered and non-overlapping")
            previous_end = vacancy.end_line
        return self


def _read_error(error: OSError | ValueError) -> HTTPException:
    if isinstance(error, FileNotFoundError):
        return HTTPException(status_code=503, detail="Review data is not prepared locally")
    return HTTPException(status_code=409, detail="Review source or labels need repair")


@router.get("/status")
def status(_access: ReviewAccess, repository: Repository) -> dict[str, object]:
    try:
        return repository.status()
    except (OSError, ValueError) as error:
        raise _read_error(error) from error


@router.get("/next")
def next_item(
    _access: ReviewAccess,
    repository: Repository,
    stratum: ReviewStratum | Literal["all"] = "fallback",
) -> dict[str, object] | None:
    try:
        return repository.next_item(None if stratum == "all" else stratum)
    except (OSError, ValueError) as error:
        raise _read_error(error) from error


@router.get("/labelled")
def labelled_items(_access: ReviewAccess, repository: Repository) -> list[dict[str, object]]:
    try:
        return repository.labelled_items()
    except (OSError, ValueError) as error:
        raise _read_error(error) from error


@router.get("/items/{message_key}")
def get_item(message_key: str, _access: ReviewAccess, repository: Repository) -> dict[str, object]:
    try:
        item = repository.get_item(message_key)
    except (OSError, ValueError) as error:
        raise _read_error(error) from error
    if item is None:
        raise HTTPException(status_code=404, detail="Alert is not in the review sample")
    return item


@router.put("/items/{message_key}/label")
def save_label(
    message_key: str,
    body: LabelInput,
    _access: ReviewAccess,
    repository: Repository,
    replace: bool = Query(default=False),
) -> dict[str, object]:
    try:
        vacancies = [
            VacancyLabel(
                start_line=row.start_line,
                end_line=row.end_line,
                title=row.title.strip(),
                tech_relevance=row.tech_relevance,
                market_scope=row.market_scope,
                market_scope_basis=row.market_scope_basis,
                posting_date=row.posting_date,
                posting_date_basis="explicit_in_alert" if row.posting_date else "unknown",
            )
            for row in body.vacancies
        ]
        label = repository.save(
            message_key,
            body.decision,
            vacancies,
            replace=replace,
            review_method=body.review_method,
            boundary_proposal_version=body.boundary_proposal_version,
            boundaries_confirmed=body.boundaries_confirmed,
        )
    except KeyError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except FileExistsError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except InvalidAnnotation as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except (OSError, ValueError) as error:
        raise _read_error(error) from error
    return {"label": label.model_dump(mode="json")}


@router.get("/items/{message_key}/boundary-proposals")
def boundary_proposals(
    message_key: str,
    _access: ReviewAccess,
    repository: Repository,
) -> dict[str, object]:
    try:
        return repository.boundary_proposals(message_key)
    except KeyError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except (OSError, ValueError) as error:
        raise _read_error(error) from error
