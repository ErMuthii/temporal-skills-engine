"""Admin-only review of the pinned global skill-extraction development sample."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from skillgap.api.auth import require_admin
from skillgap.api.routes.skill_test_review import PINNED_TAXONOMY_ID, LabelInput
from skillgap.core.config import settings
from skillgap.market.skill_development_review import SkillDevelopmentReviewRepository


def require_local_review_enabled() -> None:
    if settings.environment != "development" or not settings.annotation_review_enabled:
        raise HTTPException(404, "Local skill development review is unavailable")


router = APIRouter(
    prefix="/skill-development-review",
    tags=["local skill development review"],
    dependencies=[Depends(require_local_review_enabled), Depends(require_admin)],
)


def get_repository() -> SkillDevelopmentReviewRepository:
    taxonomy = settings.skill_test_taxonomy_file or (
        settings.annotation_data_root / "processed" / "vocabulary_versions"
        / PINNED_TAXONOMY_ID / "taxonomy.json"
    )
    return SkillDevelopmentReviewRepository(settings.annotation_data_root, taxonomy)


Repository = Annotated[SkillDevelopmentReviewRepository, Depends(get_repository)]


class SampleInput(BaseModel):
    manifest: dict[str, Any]
    sample_text: str = Field(max_length=4_000_000)


def _error(error: Exception) -> HTTPException:
    if isinstance(error, FileNotFoundError):
        return HTTPException(503, "Pinned taxonomy or development sample is unavailable")
    if isinstance(error, KeyError):
        return HTTPException(404, str(error))
    if isinstance(error, FileExistsError):
        return HTTPException(409, str(error))
    return HTTPException(422, str(error))


def _private(response: Response) -> None:
    response.headers["Cache-Control"] = "private, no-store"


@router.get("/status")
def status(repository: Repository, response: Response) -> dict[str, Any]:
    _private(response)
    try:
        return repository.status()
    except FileNotFoundError:
        return {"sample_id": None, "total": 0, "labelled": 0, "pending": 0}
    except (OSError, ValueError, KeyError) as error:
        raise _error(error) from error


@router.post("/sample")
def import_sample(body: SampleInput, repository: Repository,
                  response: Response) -> dict[str, Any]:
    _private(response)
    try:
        return repository.import_sample(body.manifest, body.sample_text)
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise _error(error) from error


@router.get("/skills")
def skills(repository: Repository, response: Response) -> list[dict[str, Any]]:
    _private(response)
    try:
        return repository.skills()
    except (OSError, ValueError, KeyError) as error:
        raise _error(error) from error


@router.get("/next")
def next_item(repository: Repository, response: Response) -> dict[str, Any] | None:
    _private(response)
    try:
        return repository.next_item()
    except (OSError, ValueError, KeyError) as error:
        raise _error(error) from error


@router.get("/reviewed")
def reviewed(repository: Repository, response: Response) -> list[dict[str, Any]]:
    _private(response)
    try:
        return repository.reviewed_items()
    except (OSError, ValueError, KeyError) as error:
        raise _error(error) from error


@router.get("/items/{key}")
def get_item(key: str, repository: Repository, response: Response) -> dict[str, Any]:
    _private(response)
    try:
        item = repository.get_item(key)
    except (OSError, ValueError, KeyError) as error:
        raise _error(error) from error
    if item is None:
        raise HTTPException(404, "Posting is not in the development sample")
    return item


@router.put("/items/{key}/label")
def save_label(key: str, body: LabelInput, repository: Repository,
               response: Response) -> dict[str, Any]:
    _private(response)
    try:
        return repository.save(
            key, body.source_text_sha256, body.technical_role,
            [mention.model_dump() for mention in body.gold_mentions],
            body.note, body.expected_revision,
        )
    except (OSError, ValueError, KeyError, FileExistsError) as error:
        raise _error(error) from error


@router.get("/export", response_class=PlainTextResponse)
def export_reviews(repository: Repository) -> PlainTextResponse:
    try:
        content = repository.export_reviews()
    except (OSError, ValueError, KeyError) as error:
        raise _error(error) from error
    return PlainTextResponse(content, headers={
        "Cache-Control": "private, no-store",
        "Content-Disposition": 'attachment; filename="skill-development-human-reviews.jsonl"',
    })
