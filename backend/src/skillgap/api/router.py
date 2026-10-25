from fastapi import APIRouter

from skillgap.api.routes.account import router as account_router
from skillgap.api.routes.annotations import router as annotations_router
from skillgap.api.routes.curriculum import router as curriculum_router
from skillgap.api.routes.eligibility import router as eligibility_router
from skillgap.api.routes.extractions import router as extractions_router
from skillgap.api.routes.health import router as health_router
from skillgap.api.routes.market import router as market_router
from skillgap.api.routes.skill_annotations import router as skill_annotations_router
from skillgap.api.routes.skill_development_review import router as skill_development_review_router
from skillgap.api.routes.skill_graph import router as skill_graph_router
from skillgap.api.routes.skill_test_review import router as skill_test_review_router
from skillgap.api.routes.vocabulary import router as vocabulary_router

api_router = APIRouter()
api_router.include_router(health_router)
api_router.include_router(account_router)
api_router.include_router(annotations_router)
api_router.include_router(skill_annotations_router)
api_router.include_router(extractions_router)
api_router.include_router(eligibility_router)
api_router.include_router(skill_test_review_router)
api_router.include_router(skill_development_review_router)
api_router.include_router(market_router)
api_router.include_router(curriculum_router)
api_router.include_router(vocabulary_router)
api_router.include_router(skill_graph_router)
