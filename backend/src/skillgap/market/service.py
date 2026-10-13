"""Transactional public import and resumable, versioned batch inference."""

import hashlib
import inspect
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from skillgap.annotation import suggestions
from skillgap.annotation.taxonomy import TAXONOMY_VERSION, TECHNOLOGY_TERMS, VOCABULARY
from skillgap.database.models import (
    MarketBatch,
    MarketCorpus,
    MarketExtraction,
    MarketPosting,
    MarketSkillEvidence,
    Skill,
)
from skillgap.extraction import engine as extraction_engine
from skillgap.extraction.engine import Method, ModelUnavailable, extract, model_snapshot
from skillgap.ingestion.manifest import sha256_file
from skillgap.market.corpus import digest_json, load_corpus


async def seed_taxonomy(session: AsyncSession) -> None:
    existing = {
        row.skill_id: row
        for row in await session.scalars(
            select(Skill).where(Skill.taxonomy_version == TAXONOMY_VERSION)
        )
    }
    for term in TECHNOLOGY_TERMS:
        values = {"name": term.name, "category": term.category, "aliases": term.aliases}
        current = existing.get(term.id)
        if current is None:
            session.add(Skill(taxonomy_version=TAXONOMY_VERSION, skill_id=term.id, **values))
        elif any(getattr(current, key) != value for key, value in values.items()):
            raise ValueError("Taxonomy changed without a new version")


async def import_corpus(session: AsyncSession, path: Path) -> dict[str, Any]:
    manifest, records = load_corpus(path)
    corpus_id = manifest["corpus_id"]
    inserted = 0
    async with session.begin():
        current_corpus = await session.get(MarketCorpus, corpus_id)
        if current_corpus is None:
            session.add(
                MarketCorpus(
                    corpus_id=corpus_id,
                    created_at=datetime.fromisoformat(manifest["created_at"]),
                    posting_count=len(records),
                    manifest=manifest,
                )
            )
            await session.flush()
        elif current_corpus.manifest != manifest:
            raise ValueError("An imported corpus manifest has changed")
        existing = {
            row.posting_key: row
            for row in await session.scalars(
                select(MarketPosting).where(MarketPosting.corpus_id == corpus_id)
            )
        }
        for row in records:
            provenance = row.model_dump(
                mode="json", exclude={"description_text", "source_metadata"}
            )
            if row.source_metadata:
                provenance["source_metadata"] = row.source_metadata
            current = existing.get(row.posting_key)
            if current is not None:
                expected_columns = {
                    "source": row.source,
                    "source_job_id": row.source_job_id,
                    "source_url": row.source_url,
                    "title": row.title,
                    "company": row.company,
                    "posted_at": row.posted_at,
                    "period": row.posted_at.date().replace(day=1),
                    "observed_at": row.observed_at,
                    "country": row.country,
                    "role_family": row.role_family,
                }
                if (
                    current.provenance != provenance
                    or current.description_text != row.description_text
                    or current.text_sha256 != row.text_sha256
                    or any(
                        getattr(current, key) != value for key, value in expected_columns.items()
                    )
                ):
                    raise ValueError("An imported public posting has changed")
                continue
            session.add(
                MarketPosting(
                    corpus_id=corpus_id,
                    posting_key=row.posting_key,
                    source=row.source,
                    source_job_id=row.source_job_id,
                    source_url=row.source_url,
                    title=row.title,
                    company=row.company,
                    description_text=row.description_text,
                    text_sha256=row.text_sha256,
                    posted_at=row.posted_at,
                    period=row.posted_at.date().replace(day=1),
                    observed_at=row.observed_at,
                    country=row.country,
                    role_family=row.role_family,
                    provenance=provenance,
                )
            )
            inserted += 1
        if len(existing) + inserted != len(records):
            raise ValueError("Database corpus contains unexpected postings")
        await seed_taxonomy(session)
    return {"corpus_id": corpus_id, "inserted": inserted, "unchanged": len(records) - inserted}


def extraction_config(method: Method, threshold: float) -> dict[str, Any]:
    if method not in {"dictionary", "gliner", "hybrid"} or not 0 < threshold < 1:
        raise ValueError("Invalid extraction method or threshold")
    weights = model_snapshot() / "pytorch_model.bin"
    if method != "dictionary" and not weights.exists():
        raise ModelUnavailable(
            "Pinned GLiNER weights unavailable; dictionary extraction can run independently"
        )
    return {
        "method": method,
        "threshold": threshold,
        "taxonomy_version": TAXONOMY_VERSION,
        "taxonomy_sha256": digest_json(VOCABULARY.model_dump(mode="json")),
        "engine_sha256": sha256_file(Path(inspect.getfile(extraction_engine))),
        "proposal_code_sha256": sha256_file(Path(inspect.getfile(suggestions))),
        "model_id": None if method == "dictionary" else suggestions.DEFAULT_MODEL,
        "model_revision": None if method == "dictionary" else extraction_engine.MODEL_REVISION,
        "weights_sha256": None if method == "dictionary" else sha256_file(weights),
    }


async def batch_extract(
    session: AsyncSession,
    corpus_id: str,
    method: Method,
    threshold: float = 0.4,
    *,
    limit: int | None = None,
) -> dict[str, Any]:
    if limit is not None and not 1 <= limit <= 20000:
        raise ValueError("limit must be 1–20000")
    config = extraction_config(method, threshold)
    batch_id = digest_json([corpus_id, config])
    corpus = await session.get(MarketCorpus, corpus_id)
    if corpus is None:
        raise ValueError("Import the frozen corpus before extraction")
    await session.execute(
        insert(MarketBatch)
        .values(
            batch_id=batch_id,
            corpus_id=corpus_id,
            created_at=datetime.now(UTC),
            status="partial",
            config=config,
        )
        .on_conflict_do_nothing(index_elements=["batch_id"])
    )
    await session.commit()
    processed = 0
    try:
        while limit is None or processed < limit:
            # Serialise each durable chunk on the batch row. A second CLI process resumes
            # from committed results rather than extracting the same postings twice.
            batch = await session.scalar(
                select(MarketBatch).where(MarketBatch.batch_id == batch_id).with_for_update()
            )
            if batch is None or batch.config != config:
                raise ValueError("Extraction batch identity mismatch")
            completed_keys = select(MarketExtraction.posting_key).where(
                MarketExtraction.batch_id == batch_id
            )
            chunk_size = min(25, limit - processed) if limit is not None else 25
            pending = list(
                await session.scalars(
                    select(MarketPosting)
                    .where(
                        MarketPosting.corpus_id == corpus_id,
                        MarketPosting.posting_key.not_in(completed_keys),
                    )
                    .order_by(MarketPosting.posting_key)
                    .limit(chunk_size)
                )
            )
            if not pending:
                batch.status = "completed"
                batch.completed_at = datetime.now(UTC)
                await session.commit()
                break
            for posting in pending:
                if (
                    hashlib.sha256(posting.description_text.encode()).hexdigest()
                    != posting.text_sha256
                ):
                    raise ValueError("Posting text changed before extraction")
                result = extract(posting.description_text, method, threshold)
                previous_end = 0
                for mention in result.mentions:
                    if (
                        posting.description_text[mention.start_char : mention.end_char]
                        != mention.surface
                        or mention.start_char < previous_end
                    ):
                        raise ValueError("Extractor produced an invalid source span")
                    previous_end = mention.end_char
                session.add(
                    MarketExtraction(
                        batch_id=batch_id,
                        posting_key=posting.posting_key,
                        corpus_id=corpus_id,
                        mention_count=len(result.mentions),
                        result=result.model_dump(mode="json", exclude={"mentions"}),
                    )
                )
                await session.flush()
                session.add_all(
                    [
                        MarketSkillEvidence(
                            batch_id=batch_id,
                            posting_key=posting.posting_key,
                            start_char=mention.start_char,
                            end_char=mention.end_char,
                            surface=mention.surface,
                            taxonomy_version=result.taxonomy_version,
                            skill_id=mention.skill_id,
                            model_score=mention.model_score,
                        )
                        for mention in result.mentions
                    ]
                )
                processed += 1
            await session.commit()
            if processed % 100 == 0:
                print(f"Extracted {processed} additional postings", flush=True)
    except Exception:
        await session.rollback()
        raise
    completed = await session.scalar(
        select(func.count())
        .select_from(MarketExtraction)
        .where(MarketExtraction.batch_id == batch_id)
    )
    batch = await session.get(MarketBatch, batch_id)
    if completed == corpus.posting_count and batch is not None:
        batch.status = "completed"
        batch.completed_at = batch.completed_at or datetime.now(UTC)
        await session.commit()
    return {
        "batch_id": batch_id,
        "corpus_id": corpus_id,
        "method": method,
        "processed_this_invocation": processed,
        "completed_postings": completed,
        "total_postings": corpus.posting_count,
        "status": batch.status if batch else "partial",
    }
