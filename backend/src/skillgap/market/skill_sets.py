"""Per-posting skill sets for a completed batch, derived once from its evidence rows.

Posting matching (E) and co-occurrence (C) read these instead of re-aggregating ~2M
evidence rows per request. Every processed posting gets a row, including postings with no
tracked skill (an empty set), so denominators can be checked against the trend report.
"""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    Select,
    SQLColumnExpression,
    String,
    cast,
    func,
    literal,
    literal_column,
    select,
)
from sqlalchemy.dialects.postgresql import ARRAY, insert
from sqlalchemy.ext.asyncio import AsyncSession

from skillgap.database.models import (
    MarketBatch,
    MarketExtraction,
    MarketPosting,
    MarketPostingSkillSet,
    MarketSkillEvidence,
    MarketSkillSetBuild,
)


async def ensure_skill_sets(session: AsyncSession, batch_id: str) -> int:
    """Build the batch's skill sets if they are missing; returns the posting count."""
    built = await session.get(MarketSkillSetBuild, batch_id)
    if built is not None:
        return built.posting_count
    batch = await session.get(MarketBatch, batch_id)
    if batch is None or batch.status != "completed":
        raise ValueError("Posting skill sets need a completed extraction batch")

    retired = batch.config.get("reporting_retired_domain_ids", [])
    parent_id = batch.config.get("raw_parent_batch_id")
    parent = await session.get(MarketBatch, parent_id) if retired and parent_id else None
    parent_build = None
    if parent and parent.status == "completed" and parent.corpus_id == batch.corpus_id:
        parent_build = await session.get(MarketSkillSetBuild, parent.batch_id)
    if parent_build is not None:
        # Curating this batch only removes skill IDs. The posting set and metadata are shared.
        source = MarketPostingSkillSet
        skill_ids: SQLColumnExpression[list[str]] = source.skill_ids
        for skill_id in retired:
            skill_ids = func.array_remove(skill_ids, skill_id)
        rows = (
            select(literal(batch_id), source.posting_key, source.role_family, source.country,
                   source.period, skill_ids)
            .where(source.batch_id == parent_build.batch_id)
        )
    else:
        rows = _rows_from_evidence(batch_id)

    # One transaction with the marker, so a half-built set is never read as complete.
    await session.execute(
        insert(MarketPostingSkillSet)
        .from_select(["batch_id", "posting_key", "role_family", "country", "period",
                      "skill_ids"], rows)
        .on_conflict_do_nothing()
    )
    count = await session.scalar(
        select(func.count()).select_from(MarketPostingSkillSet)
        .where(MarketPostingSkillSet.batch_id == batch_id)
    )
    await session.execute(
        insert(MarketSkillSetBuild)
        .values(batch_id=batch_id, posting_count=count, built_at=datetime.now(UTC))
        .on_conflict_do_nothing()
    )
    await session.commit()
    return int(count or 0)


def _rows_from_evidence(batch_id: str) -> Select[Any]:
    evidence = MarketSkillEvidence
    skill_ids = func.coalesce(
        func.array_agg(func.distinct(evidence.skill_id)).filter(evidence.skill_id.is_not(None)),
        cast(literal_column("ARRAY[]::varchar[]"), ARRAY(String)),
    )
    return (
        select(literal(batch_id), MarketPosting.posting_key, MarketPosting.role_family,
               MarketPosting.country, MarketPosting.period, skill_ids)
        .select_from(MarketExtraction)
        .join(MarketPosting, (MarketPosting.corpus_id == MarketExtraction.corpus_id)
              & (MarketPosting.posting_key == MarketExtraction.posting_key))
        .outerjoin(evidence, (evidence.batch_id == MarketExtraction.batch_id)
                   & (evidence.posting_key == MarketExtraction.posting_key))
        .where(MarketExtraction.batch_id == batch_id)
        .group_by(MarketPosting.posting_key, MarketPosting.role_family, MarketPosting.country,
                  MarketPosting.period)
    )
