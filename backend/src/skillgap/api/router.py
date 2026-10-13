from fastapi import APIRouter

from skillgap.api.routes.annotations import router as annotations_router
from skillgap.api.routes.extractions import router as extractions_router
from skillgap.api.routes.health import router as health_router
from skillgap.api.routes.market import router as market_router
from skillgap.api.routes.skill_annotations import router as skill_annotations_router

api_router = APIRouter()
api_router.include_router(health_router)
api_router.include_router(annotations_router)
api_router.include_router(skill_annotations_router)
api_router.include_router(extractions_router)
api_router.include_router(market_router)
