# syntax=docker/dockerfile:1.7

FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

COPY --from=ghcr.io/astral-sh/uv:0.12.13 /uv /uvx /bin/

WORKDIR /app

FROM base AS development

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --all-groups --no-install-project

# Same optional CV model runtime as production (see below).
ARG CV_MODEL=false
RUN if [ "$CV_MODEL" = "true" ]; then \
      uv pip install --no-cache --index-url https://download.pytorch.org/whl/cpu "torch==2.14.1" && \
      uv pip install --no-cache "gliner==0.2.24" "transformers==4.57.6"; \
    fi

COPY src ./src
COPY tests ./tests
COPY alembic.ini ./alembic.ini
COPY migrations ./migrations
RUN uv sync --frozen --all-groups --inexact

EXPOSE 8000
CMD ["uv", "run", "--no-sync", "uvicorn", "skillgap.api.main:app", "--host", "0.0.0.0", "--port", "8000", "--reload"]

FROM base AS production

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

# CV_MODEL=true adds the CV skill model's runtime: CPU-only PyTorch (the PyPI build bundles CUDA,
# several GB a CPU server never uses) and GLiNER, at the versions in uv.lock. The model folder
# itself is mounted at run time (CV_MODEL_PATH), never copied into the image.
ARG CV_MODEL=false
RUN if [ "$CV_MODEL" = "true" ]; then \
      uv pip install --no-cache --index-url https://download.pytorch.org/whl/cpu "torch==2.14.1" && \
      uv pip install --no-cache "gliner==0.2.24" "transformers==4.57.6"; \
    fi

COPY src ./src
COPY alembic.ini ./alembic.ini
COPY migrations ./migrations
RUN uv sync --frozen --no-dev --inexact

# The app only reads /app; a recursive chown would copy the whole environment into a new layer.
RUN useradd --create-home --uid 10001 appuser
USER appuser

EXPOSE 8000
CMD ["uv", "run", "--no-sync", "uvicorn", "skillgap.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
