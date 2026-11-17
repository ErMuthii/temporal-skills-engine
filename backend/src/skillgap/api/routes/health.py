from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel

from skillgap.core.config import settings
from skillgap.services.cv_model import cv_model

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    status: str
    service: str
    environment: str
    # The API is healthy without the CV model; this says whether CV uploads can use it.
    cv_model: dict[str, Any]


@router.get("/health", response_model=HealthResponse)
async def health_check() -> HealthResponse:
    return HealthResponse(
        status="healthy",
        service=settings.app_name,
        environment=settings.environment,
        cv_model=cv_model.status(),
    )
