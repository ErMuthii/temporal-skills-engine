"""Transactional public import and resumable, versioned batch inference."""

import hashlib
import inspect
from datetime import UTC, datetime
from itertools import batched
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
from skillgap.market.corpus import digest_json, iter_corpus_records, validate_corpus
from skillgap.market.vocabulary_store import register_vocabulary


async def seed_taxonomy(session: AsyncSession) -> None:
    existing = {
        row.skill_id: row
        for row in await session.scalars(
            select(Skill).where(Skill.taxonomy_version == TAXONOMY_VERSION)
        )
    }
    for term in TECHNOLOGY_TERMS:
        values = {"name": term.name, "category": term.category, "kind": term.kind,
                  "aliases": term.aliases}
        current = existing.get(term.id)
        if current is None:
            session.add(Skill(taxonomy_version=TAXONOMY_VERSION, skill_id=term.id, **values))
        elif any(getattr(current, key) != value for key, value in values.items()):
            raise ValueError("Taxonomy changed without a new version")
    await register_vocabulary(session, VOCABULARY)


async def import_corpus(session: AsyncSession, path: Path) -> dict[str, Any]:
    # Preflight the complete file before touching the database. The second pass
    # inserts bounded chunks so a full public corpus does not exhaust an 8 GB Mac.
    manifest = validate_corpus(path)
    if manifest.get("source_complete") is False:
        raise ValueError("Partial cloud corpus is for evaluation only, not market percentages")
    corpus_id = manifest["corpus_id"]
    inserted = 0
    async with session.begin():
        current_corpus = await session.get(MarketCorpus, corpus_id)
        fresh_corpus = current_corpus is None
        if current_corpus is None:
            session.add(
                MarketCorpus(
                    corpus_id=corpus_id,
                    created_at=datetime.fromisoformat(manifest["created_at"]),
                    posting_count=manifest["posting_count"],
                    manifest=manifest,
                )
            )
            await session.flush()
        elif current_corpus.manifest != manifest:
            raise ValueError("An imported corpus manifest has changed")
        for chunk in batched(iter_corpus_records(path, manifest), 100):
            existing = (
                {}
                if fresh_corpus
                else {
                    row.posting_key: row
                    for row in await session.scalars(
                        select(MarketPosting).where(
                            MarketPosting.corpus_id == corpus_id,
                            MarketPosting.posting_key.in_([item.posting_key for item in chunk]),
                        )
                    )
                }
            )
            pending = []
            for row in chunk:
                provenance = row.model_dump(
                    mode="json", exclude={"description_text", "source_metadata"}
                )
                if row.source_metadata:
                    provenance["source_metadata"] = row.source_metadata
                values = {
                    "corpus_id": corpus_id,
                    "posting_key": row.posting_key,
                    "source": row.source,
                    "source_job_id": row.source_job_id,
                    "source_url": row.source_url,
                    "title": row.title,
                    "company": row.company,
                    "description_text": row.description_text,
                    "text_sha256": row.text_sha256,
                    "posted_at": row.posted_at,
                    "period": row.posted_at.date().replace(day=1),
                    "observed_at": row.observed_at,
                    "country": row.country,
                    "role_family": row.role_family,
                    "provenance": provenance,
                }
                current = existing.get(row.posting_key)
                if current is not None:
                    if any(getattr(current, key) != value for key, value in values.items()):
                        raise ValueError("An imported public posting has changed")
                    continue
                pending.append(values)
            if pending:
                await session.execute(MarketPosting.__table__.insert(), pending)
                inserted += len(pending)
                if inserted % 5000 == 0:
                    print(f"Imported {inserted} frozen postings (transaction pending)", flush=True)
        database_count = await session.scalar(
            select(func.count())
            .select_from(MarketPosting)
            .where(MarketPosting.corpus_id == corpus_id)
        )
        if database_count != manifest["posting_count"]:
            raise ValueError("Database corpus contains unexpected postings")
        await seed_taxonomy(session)
    return {
        "corpus_id": corpus_id,
        "inserted": inserted,
        "unchanged": manifest["posting_count"] - inserted,
    }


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
        "coordination_version": None if method == "gliner" else suggestions.COORDINATION_VERSION,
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
    await seed_taxonomy(session)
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
    last_posting_key: str | None = None
    try:
        while limit is None or processed < limit:
            # Serialise each durable chunk on the batch row. A second CLI process resumes
            # from committed results rather than extracting the same postings twice.
            batch = await session.scalar(
                select(MarketBatch).where(MarketBatch.batch_id == batch_id).with_for_update()
            )
            if batch is None or batch.config != config:
                raise ValueError("Extraction batch identity mismatch")
            if processed == 0:
                completed_count, last_completed_key = (
                    await session.execute(
                        select(func.count(), func.max(MarketExtraction.posting_key)).where(
                            MarketExtraction.batch_id == batch_id
                        )
                    )
                ).one()
                if last_completed_key is not None:
                    prefix_count = await session.scalar(
                        select(func.count())
                        .select_from(MarketPosting)
                        .where(
                            MarketPosting.corpus_id == corpus_id,
                            MarketPosting.posting_key <= last_completed_key,
                        )
                    )
                    # A contiguous committed prefix can resume directly after its final key.
                    # If a batch has holes, retain the anti-join search below instead.
                    if prefix_count == completed_count:
                        last_posting_key = last_completed_key
            completed_posting = (
                select(MarketExtraction.posting_key)
                .where(
                    MarketExtraction.batch_id == batch_id,
                    MarketExtraction.posting_key == MarketPosting.posting_key,
                )
                .exists()
            )
            chunk_size = min(100, limit - processed) if limit is not None else 100
            pending_query = select(MarketPosting).where(
                MarketPosting.corpus_id == corpus_id,
                ~completed_posting,
            )
            if last_posting_key is not None:
                pending_query = pending_query.where(MarketPosting.posting_key > last_posting_key)
            pending = list(
                await session.scalars(
                    pending_query.order_by(MarketPosting.posting_key).limit(chunk_size)
                )
            )
            if not pending:
                batch.status = "completed"
                batch.completed_at = datetime.now(UTC)
                await session.commit()
                break
            extraction_rows: list[MarketExtraction] = []
            evidence_rows: list[MarketSkillEvidence] = []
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
                extraction_rows.append(
                    MarketExtraction(
                        batch_id=batch_id,
                        posting_key=posting.posting_key,
                        corpus_id=corpus_id,
                        mention_count=len(result.mentions),
                        result=result.model_dump(mode="json", exclude={"mentions"}),
                    )
                )
                evidence_rows.extend(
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
                )
                processed += 1
            session.add_all(extraction_rows)
            await session.flush()
            session.add_all(evidence_rows)
            await session.commit()
            last_posting_key = pending[-1].posting_key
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
