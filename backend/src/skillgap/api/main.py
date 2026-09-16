from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from skillgap.api.router import api_router
from skillgap.api.routes.health import HealthResponse, health_check
from skillgap.core.config import settings
from skillgap.core.logging import configure_logging

configure_logging(settings.debug)

app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    debug=settings.debug,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router, prefix=settings.api_v1_prefix)
app.add_api_route("/health", health_check, methods=["GET"], response_model=HealthResponse)


@app.get("/", tags=["meta"])
async def root() -> dict[str, str]:
    return {
        "name": settings.app_name,
        "documentation": "/docs",
        "health": "/health",
    }
