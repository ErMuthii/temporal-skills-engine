"""Propose a student's skills from their CV against one batch; nothing is persisted.

The file and its text live only in this call's memory. They are not logged, written to disk,
stored in the database or sent to any outside service; the CV model runs inside this process.
"""

import time
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from skillgap.core.config import MAX_KNOWN_SKILLS, settings
from skillgap.database.models import MarketBatch, UserPreference
from skillgap.extraction.cv import detect_skills, prepare_cv_text
from skillgap.market.vocabulary_store import batch_vocabulary
from skillgap.preprocessing.documents import document_text
from skillgap.services.cv_model import cv_model

MAX_CV_BYTES = 5 * 1024 * 1024
MAX_CV_PAGES = 20


async def propose_cv_skills(
    session: AsyncSession, batch_id: str, user_id: str, data: bytes
) -> dict[str, Any]:
    if not data:
        raise ValueError("The uploaded file is empty")
    if len(data) > MAX_CV_BYTES:
        raise ValueError("CVs are limited to 5 MB")
    vocabulary = await batch_vocabulary(session, batch_id)
    preference = await session.get(UserPreference, user_id)
    known_ids = preference.known_skill_ids if preference else []
    text = document_text(data, max_pages=MAX_CV_PAGES)
    batch = await session.get(MarketBatch, batch_id)
    coordination = bool(batch is not None and batch.config.get("coordination_version"))
    began = time.perf_counter()
    spans, model_state = await cv_model.spans(prepare_cv_text(text),
                                              settings.cv_model_timeout_seconds)
    elapsed_ms = round((time.perf_counter() - began) * 1000)
    result = detect_skills(
        text,
        vocabulary,
        known_ids,
        coordination=coordination,
        model_spans=spans,
    )
    return {
        "batch_id": batch_id,
        "selection_limit": max(0, MAX_KNOWN_SKILLS - len(known_ids)),
        **result,
        "model": {
            **cv_model.status(),
            # ready, disabled, loading, failed, timeout or error for this request.
            "state": model_state,
            "elapsed_ms": elapsed_ms if spans is not None else None,
            "spans": len(spans) if spans is not None else None,
        },
    }
