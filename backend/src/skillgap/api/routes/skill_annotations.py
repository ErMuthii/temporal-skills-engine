"""Development-only HTTP adapter for exact skill-span review."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, model_validator

from skillgap.annotation.skills import (
    InvalidSkillAnnotation,
    SkillMention,
    SkillReviewRepository,
)
from skillgap.annotation.taxonomy import TAXONOMY_VERSION, TECHNOLOGY_TERMS
from skillgap.api.auth import require_admin
from skillgap.api.routes.annotations import require_review_enabled
from skillgap.core.config import settings

router = APIRouter(
    prefix="/skill-annotations",
    tags=["local annotation"],
    dependencies=[Depends(require_review_enabled), Depends(require_admin)],
)
ReviewAccess = Annotated[None, Depends(require_review_enabled)]


def get_skill_repository(
    queue: Literal["development", "train_pool"] = "development",
) -> SkillReviewRepository:
    return SkillReviewRepository(settings.annotation_data_root, queue=queue)


Repository = Annotated[SkillReviewRepository, Depends(get_skill_repository)]


class SkillLabelInput(BaseModel):
    decision: Literal["annotated", "no_explicit_skills", "deferred"]
    mentions: list[SkillMention] = Field(default_factory=list)
    review_method: Literal["manual", "assisted"] = "manual"
    suggestion_run_id: str | None = None

    @model_validator(mode="after")
    def check_decision(self) -> SkillLabelInput:
        if (self.review_method == "assisted") != bool(self.suggestion_run_id):
            raise ValueError("Assisted review needs a suggestion run ID")
        if (self.decision == "annotated") != bool(self.mentions):
            raise ValueError("Annotated needs mentions; other decisions need none")
        return self


def _read_error(error: OSError | ValueError) -> HTTPException:
    if isinstance(error, FileNotFoundError):
        return HTTPException(status_code=503, detail="Build the canonical dataset locally first")
    return HTTPException(status_code=409, detail="Skill review source or labels need repair")


@router.get("/taxonomy")
def taxonomy(_access: ReviewAccess) -> dict[str, object]:
    return {
        "version": TAXONOMY_VERSION,
        "terms": [term.model_dump(mode="json") for term in TECHNOLOGY_TERMS],
    }


@router.get("/status")
def status(_access: ReviewAccess, repository: Repository) -> dict[str, int]:
    try:
        return repository.status()
    except (OSError, ValueError) as error:
        raise _read_error(error) from error


@router.get("/curation")
def curation(_access: ReviewAccess, repository: Repository) -> dict[str, object]:
    from skillgap.annotation.skill_dataset import _audit

    try:
        vacancies, labels = repository._checked()
        audit, result = _audit(vacancies, labels)
        names = {term.id: term.name for term in TECHNOLOGY_TERMS}
        for term in result["terms"]:
            term["existing_alias_name"] = names.get(term["existing_alias_id"])
            for occurrence in term["occurrences"]:
                occurrence["title"] = vacancies[occurrence["vacancy_key"]].title
        result["boundary_whitespace_review"] = audit["boundary_whitespace_review"]
        return result
    except (OSError, ValueError) as error:
        raise _read_error(error) from error


@router.get("/next")
def next_item(_access: ReviewAccess, repository: Repository) -> dict[str, object] | None:
    try:
        return repository.next_item()
    except (OSError, ValueError) as error:
        raise _read_error(error) from error


@router.get("/labelled")
def labelled_items(_access: ReviewAccess, repository: Repository) -> list[dict[str, object]]:
    try:
        return repository.labelled_items()
    except (OSError, ValueError) as error:
        raise _read_error(error) from error


@router.get("/items/{vacancy_key}")
def get_item(vacancy_key: str, _access: ReviewAccess, repository: Repository) -> dict[str, object]:
    try:
        item = repository.get_item(vacancy_key)
    except (OSError, ValueError) as error:
        raise _read_error(error) from error
    if item is None:
        raise HTTPException(status_code=404, detail="Vacancy is not in the skill review queue")
    return item


@router.put("/items/{vacancy_key}/label")
def save_label(
    vacancy_key: str,
    body: SkillLabelInput,
    _access: ReviewAccess,
    repository: Repository,
    replace: bool = Query(default=False),
) -> dict[str, object]:
    try:
        label = repository.save(
            vacancy_key,
            body.decision,
            body.mentions,
            replace=replace,
            review_method=body.review_method,
            suggestion_run_id=body.suggestion_run_id,
        )
    except KeyError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except FileExistsError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except InvalidSkillAnnotation as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except (OSError, ValueError) as error:
        raise _read_error(error) from error
    return {"label": label.model_dump(mode="json")}


@router.get("/items/{vacancy_key}/suggestions")
def suggestions(
    vacancy_key: str, _access: ReviewAccess, repository: Repository
) -> dict[str, object]:
    try:
        return repository.suggestions(vacancy_key)
    except KeyError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except (OSError, ValueError) as error:
        raise _read_error(error) from error
