"""Private development workflow, opt-in and never exposed in production."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.exc import SQLAlchemyError

from skillgap.api.auth import require_admin
from skillgap.api.dependencies import DatabaseSession
from skillgap.core.config import settings
from skillgap.database.repositories import WorkflowRepository
from skillgap.extraction.engine import Method, ModelUnavailable
from skillgap.services.extraction import extract_vacancy


def require_workflow_enabled() -> None:
    if settings.environment != "development" or not (
        settings.extraction_workflow_enabled or settings.annotation_review_enabled
    ):
        raise HTTPException(404, "Local extraction workflow is unavailable")


router = APIRouter(
    prefix="/workflow",
    tags=["local extraction"],
    dependencies=[Depends(require_workflow_enabled), Depends(require_admin)],
)


class ExtractionInput(BaseModel):
    method: Method = "dictionary"
    threshold: float = Field(default=0.4, gt=0, lt=1)


def database_error() -> HTTPException:
    return HTTPException(
        503, "Database unavailable or not migrated. Start db and run make migrate."
    )


@router.get("/vacancies")
async def list_vacancies(
    session: DatabaseSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict[str, object]:
    try:
        items = await WorkflowRepository(session).list_vacancies(limit + 1, offset)
        return {
            "items": items[:limit],
            "next_offset": offset + limit if len(items) > limit else None,
        }
    except SQLAlchemyError as error:
        raise database_error() from error


@router.get("/vacancies/{key}")
async def get_vacancy(key: str, session: DatabaseSession) -> dict[str, object]:
    try:
        vacancy = await WorkflowRepository(session).vacancy(key)
        if vacancy is None:
            raise HTTPException(404, "Verified tech vacancy not found")
        return vacancy.canonical
    except SQLAlchemyError as error:
        raise database_error() from error
    except ValueError as error:
        raise HTTPException(409, str(error)) from error


@router.get("/vacancies/{key}/runs")
async def list_runs(key: str, session: DatabaseSession) -> dict[str, object]:
    try:
        repo = WorkflowRepository(session)
        if await repo.vacancy(key) is None:
            raise HTTPException(404, "Verified tech vacancy not found")
        return {"items": await repo.runs(key)}
    except SQLAlchemyError as error:
        raise database_error() from error
    except ValueError as error:
        raise HTTPException(409, str(error)) from error


@router.post("/vacancies/{key}/runs", status_code=201)
async def create_run(
    key: str, body: ExtractionInput, session: DatabaseSession
) -> dict[str, object]:
    try:
        result = await extract_vacancy(
            WorkflowRepository(session), key, body.method, body.threshold
        )
        if result is None:
            raise HTTPException(404, "Verified tech vacancy not found")
        return result
    except ModelUnavailable as error:
        raise HTTPException(503, str(error)) from error
    except SQLAlchemyError as error:
        raise database_error() from error
    except ValueError as error:
        raise HTTPException(409, str(error)) from error
