from fastapi import APIRouter

from skillgap.api.routes.annotations import router as annotations_router
from skillgap.api.routes.health import router as health_router

api_router = APIRouter()
api_router.include_router(health_router)
api_router.include_router(annotations_router)
