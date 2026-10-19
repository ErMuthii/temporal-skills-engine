"""Development-only, admin-only blind eligibility review."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from skillgap.api.auth import require_admin
from skillgap.core.config import settings
from skillgap.market.eligibility_review import EligibilityReviewRepository


def require_eligibility_review_enabled() -> None:
    if settings.environment != "development" or not settings.annotation_review_enabled:
        raise HTTPException(404, "Local eligibility review is unavailable")


router = APIRouter(
    prefix="/eligibility-review",
    tags=["local eligibility review"],
    dependencies=[Depends(require_eligibility_review_enabled), Depends(require_admin)],
)


def get_repository() -> EligibilityReviewRepository:
    return EligibilityReviewRepository(settings.annotation_data_root)


Repository = Annotated[EligibilityReviewRepository, Depends(get_repository)]


class SampleInput(BaseModel):
    manifest: dict[str, Any]
    sample_text: str = Field(max_length=4_000_000)


class LabelInput(BaseModel):
    source_row_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    technical_role: bool
    note: str = Field(default="", max_length=1000)


def _error(error: Exception) -> HTTPException:
    if isinstance(error, FileNotFoundError):
        return HTTPException(503, "Import a frozen eligibility sample first")
    if isinstance(error, KeyError):
        return HTTPException(404, str(error))
    if isinstance(error, FileExistsError):
        return HTTPException(409, str(error))
    return HTTPException(422, str(error))


@router.get("/status")
def status(repository: Repository) -> dict[str, Any]:
    try:
        return repository.status()
    except (OSError, ValueError, KeyError) as error:
        raise _error(error) from error


@router.post("/sample")
def import_sample(body: SampleInput, repository: Repository) -> dict[str, Any]:
    try:
        return repository.import_sample(body.manifest, body.sample_text)
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise _error(error) from error


@router.get("/next")
def next_item(repository: Repository) -> dict[str, Any] | None:
    try:
        return repository.next_item()
    except (OSError, ValueError, KeyError) as error:
        raise _error(error) from error


@router.get("/labelled")
def labelled(repository: Repository) -> list[dict[str, Any]]:
    try:
        return repository.labelled_items()
    except (OSError, ValueError, KeyError) as error:
        raise _error(error) from error


@router.get("/items/{key}")
def get_item(key: str, repository: Repository) -> dict[str, Any]:
    try:
        item = repository.get_item(key)
    except (OSError, ValueError, KeyError) as error:
        raise _error(error) from error
    if item is None:
        raise HTTPException(404, "Posting is not in the active sample")
    return item


@router.put("/items/{key}/label")
def save_label(key: str, body: LabelInput, repository: Repository,
               replace: bool = Query(default=False)) -> dict[str, Any]:
    try:
        return repository.save(key, body.source_row_sha256, body.technical_role,
                               body.note, replace=replace)
    except (OSError, ValueError, KeyError, FileExistsError) as error:
        raise _error(error) from error


@router.get("/export", response_class=PlainTextResponse)
def export_reviews(repository: Repository) -> PlainTextResponse:
    try:
        content = repository.export_reviews()
    except (OSError, ValueError, KeyError) as error:
        raise _error(error) from error
    return PlainTextResponse(content, headers={
        "Content-Disposition": 'attachment; filename="eligibility-reviews.jsonl"'
    })
