from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware

from skillgap.api.router import api_router
from skillgap.api.routes.health import HealthResponse, health_check
from skillgap.core.config import settings
from skillgap.core.logging import configure_logging
from skillgap.services.cv_model import cv_model

configure_logging(settings.debug)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    # Loads in the background: the API serves at once, CV uploads use the model when ready.
    cv_model.start()
    yield


app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    debug=settings.debug,
    lifespan=lifespan,
)

app.add_middleware(
    GZipMiddleware,
    minimum_size=1000,
    compresslevel=3,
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
