"""Admin-only blind review of the frozen global skill-extraction test sample."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from skillgap.api.auth import require_admin
from skillgap.core.config import settings
from skillgap.market.skill_test_review import SkillTestReviewRepository

PINNED_TAXONOMY_ID = "6a1c8b7ee55ff4b4d1dba3c42c00b40c12a1ebfff468d6ea2141a89fa92ba870"


def require_local_review_enabled() -> None:
    if settings.environment != "development" or not settings.annotation_review_enabled:
        raise HTTPException(404, "Local skill-test review is unavailable")


router = APIRouter(
    prefix="/skill-test-review",
    tags=["local blind skill-test review"],
    dependencies=[Depends(require_local_review_enabled), Depends(require_admin)],
)


def get_repository() -> SkillTestReviewRepository:
    taxonomy = settings.skill_test_taxonomy_file or (
        settings.annotation_data_root / "processed" / "vocabulary_versions"
        / PINNED_TAXONOMY_ID / "taxonomy.json"
    )
    return SkillTestReviewRepository(
        settings.annotation_data_root, settings.skill_test_sample_id, taxonomy
    )


Repository = Annotated[SkillTestReviewRepository, Depends(get_repository)]


class MentionInput(BaseModel):
    start_char: int = Field(ge=0)
    end_char: int = Field(gt=0)
    skill_id: str | None = None


class LabelInput(BaseModel):
    source_text_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    technical_role: bool
    gold_mentions: list[MentionInput] = Field(max_length=100)
    note: str = Field(default="", max_length=1000)
    expected_revision: int = Field(ge=0)


def _error(error: Exception) -> HTTPException:
    if isinstance(error, FileNotFoundError):
        return HTTPException(503, "Frozen skill-test sample or taxonomy is unavailable")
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
    except (OSError, ValueError, KeyError) as error:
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
        raise HTTPException(404, "Posting is not in the frozen test sample")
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
        "Content-Disposition": 'attachment; filename="skill-test-human-reviews.jsonl"',
    })
