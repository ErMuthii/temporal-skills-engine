"""Propose a student's skills from their CV against one batch; nothing is persisted.

The file and its text live only in this call's memory. They are not logged, written to
disk, stored in the database or sent to any model.
"""

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from skillgap.database.models import MarketBatch, UserPreference
from skillgap.extraction.cv import detect_skills
from skillgap.market.vocabulary_store import batch_vocabulary
from skillgap.preprocessing.documents import document_text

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
    text = document_text(data, max_pages=MAX_CV_PAGES)
    batch = await session.get(MarketBatch, batch_id)
    coordination = bool(batch is not None and batch.config.get("coordination_version"))
    result = detect_skills(
        text,
        vocabulary,
        preference.known_skill_ids if preference else [],
        coordination=coordination,
    )
    return {"batch_id": batch_id, **result}
