"""Orchestrate off-event-loop inference without writing annotation files."""

from typing import Any

from starlette.concurrency import run_in_threadpool

from skillgap.database.repositories import WorkflowRepository
from skillgap.extraction.engine import Method, extract


async def extract_vacancy(
    repository: WorkflowRepository, key: str, method: Method, threshold: float
) -> dict[str, Any] | None:
    vacancy = await repository.vacancy(key)
    if vacancy is None:
        return None
    result = await run_in_threadpool(extract, vacancy.description_text, method, threshold)
    return await repository.save_run(vacancy, result)
