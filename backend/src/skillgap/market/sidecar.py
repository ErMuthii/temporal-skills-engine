"""Import the immutable Colab dictionary sidecar without re-running extraction."""

import gzip
import json
from collections.abc import Iterator
from datetime import UTC, datetime
from itertools import batched, zip_longest
from pathlib import Path
from typing import Any

from sqlalchemy import func, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from skillgap.annotation.taxonomy import SKILL_IDS, TAXONOMY_VERSION
from skillgap.database.models import (
    MarketBatch,
    MarketCorpus,
    MarketExtraction,
    MarketPosting,
    MarketSkillEvidence,
)
from skillgap.ingestion.manifest import sha256_file
from skillgap.market.corpus import PostingRecord, digest_json, verified_corpus_manifest
from skillgap.market.service import seed_taxonomy

SIDECAR_IMPORT_VERSION = "frozen-cloud-dictionary/v1"


def _rows(path: Path) -> Iterator[tuple[PostingRecord, dict[str, Any]]]:
    with (
        (path / "postings.jsonl").open(encoding="utf-8") as postings,
        gzip.open(path / "extractions.jsonl.gz", "rt", encoding="utf-8") as extractions,
    ):
        for posting_line, extraction_line in zip_longest(postings, extractions):
            if posting_line is None or extraction_line is None:
                raise ValueError("Frozen postings and extraction sidecar have different lengths")
            posting = PostingRecord.model_validate_json(posting_line)
            sidecar = json.loads(extraction_line)
            if sidecar.get("posting_key") != posting.posting_key:
                raise ValueError("Frozen extraction order or posting key mismatch")
            result = sidecar.get("extraction")
            if not isinstance(result, dict) or not isinstance(result.get("mentions"), list):
                raise ValueError("Malformed frozen extraction")
            if (
                result.get("method") != "dictionary"
                or result.get("source_text_hash") != posting.text_sha256
                or result.get("taxonomy_version") != TAXONOMY_VERSION
            ):
                raise ValueError("Frozen extraction method, source text or taxonomy mismatch")
            previous_end = 0
            for mention in result["mentions"]:
                start, end = mention.get("start_char"), mention.get("end_char")
                if (
                    type(start) is not int
                    or type(end) is not int
                    or not 0 <= start < end <= len(posting.description_text)
                    or start < previous_end
                    or posting.description_text[start:end] != mention.get("surface")
                    or (
                        mention.get("skill_id") is not None
                        and mention["skill_id"] not in SKILL_IDS
                    )
                ):
                    raise ValueError("Invalid frozen skill mention or taxonomy ID")
                previous_end = end
            yield posting, result


def validate_sidecar(path: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    """Preflight both immutable files and every aligned mention before database writes."""
    manifest = verified_corpus_manifest(path)
    if manifest.get("source_complete") is not True:
        raise ValueError("Only a complete cloud corpus can produce market percentages")
    if sha256_file(path / "extractions.jsonl.gz") != manifest["extractions_sha256"]:
        raise ValueError("Frozen extraction sidecar checksum mismatch")
    count = mentions = 0
    taxonomy_hash: str | None = None
    for _, result in _rows(path):
        current_hash = result.get("taxonomy_sha256")
        if not isinstance(current_hash, str) or (
            taxonomy_hash is not None and taxonomy_hash != current_hash
        ):
            raise ValueError("Frozen extraction taxonomy fingerprint mismatch")
        taxonomy_hash = current_hash
        count += 1
        mentions += len(result["mentions"])
    if count != manifest["posting_count"] or mentions != manifest["mention_count"]:
        raise ValueError("Frozen extraction count mismatch")
    config = {
        "version": SIDECAR_IMPORT_VERSION,
        "method": "dictionary",
        "taxonomy_version": TAXONOMY_VERSION,
        "taxonomy_sha256": taxonomy_hash,
        "source_run_id": manifest["parameters"]["run_id"],
        "postings_sha256": manifest["postings_sha256"],
        "sidecar_sha256": manifest["extractions_sha256"],
    }
    return manifest, config


async def import_cloud_sidecar(
    session: AsyncSession, path: Path, *, chunk_size: int = 100
) -> dict[str, Any]:
    if not 1 <= chunk_size <= 500:
        raise ValueError("Sidecar import chunk_size must be 1–500")
    manifest, config = validate_sidecar(path)
    corpus_id = manifest["corpus_id"]
    batch_id = digest_json([corpus_id, config])
    async with session.begin():
        corpus = await session.get(MarketCorpus, corpus_id)
        if corpus is None or corpus.manifest != manifest:
            raise ValueError("Import the matching frozen corpus before its extraction sidecar")
        posting_count = await session.scalar(
            select(func.count())
            .select_from(MarketPosting)
            .where(MarketPosting.corpus_id == corpus_id)
        )
        if posting_count != manifest["posting_count"]:
            raise ValueError("The frozen corpus import is incomplete")
        await seed_taxonomy(session)
        batch = await session.get(MarketBatch, batch_id)
        if batch is None:
            session.add(
                MarketBatch(
                    batch_id=batch_id,
                    corpus_id=corpus_id,
                    created_at=datetime.now(UTC),
                    status="partial",
                    config=config,
                )
            )
        elif batch.config != config or batch.corpus_id != corpus_id:
            raise ValueError("Existing extraction batch identity mismatch")

    inserted = 0
    for chunk in batched(_rows(path), chunk_size):
        keys = [posting.posting_key for posting, _ in chunk]
        async with session.begin():
            completed = set(
                await session.scalars(
                    select(MarketExtraction.posting_key).where(
                        MarketExtraction.batch_id == batch_id,
                        MarketExtraction.posting_key.in_(keys),
                    )
                )
            )
            extraction_values = []
            evidence_values: list[dict[str, Any]] = []
            for posting, result in chunk:
                if posting.posting_key in completed:
                    continue
                mentions = result["mentions"]
                extraction_values.append(
                    {
                        "batch_id": batch_id,
                        "posting_key": posting.posting_key,
                        "corpus_id": corpus_id,
                        "mention_count": len(mentions),
                        "result": {
                            key: value for key, value in result.items() if key != "mentions"
                        },
                    }
                )
                evidence_values.extend(
                    {
                        "batch_id": batch_id,
                        "posting_key": posting.posting_key,
                        "start_char": mention["start_char"],
                        "end_char": mention["end_char"],
                        "surface": mention["surface"],
                        "taxonomy_version": TAXONOMY_VERSION,
                        "skill_id": mention.get("skill_id"),
                        "model_score": mention.get("model_score"),
                    }
                    for mention in mentions
                )
            if extraction_values:
                await session.execute(insert(MarketExtraction), extraction_values)
                if evidence_values:
                    await session.execute(insert(MarketSkillEvidence), evidence_values)
                inserted += len(extraction_values)
        if inserted and inserted % 1000 == 0:
            print(f"Imported {inserted} additional frozen extractions", flush=True)

    async with session.begin():
        completed_count = await session.scalar(
            select(func.count())
            .select_from(MarketExtraction)
            .where(MarketExtraction.batch_id == batch_id)
        )
        evidence_count = await session.scalar(
            select(func.count())
            .select_from(MarketSkillEvidence)
            .where(MarketSkillEvidence.batch_id == batch_id)
        )
        if (
            completed_count != manifest["posting_count"]
            or evidence_count != manifest["mention_count"]
        ):
            raise ValueError("Imported frozen extraction counts do not match the manifest")
        batch = await session.get(MarketBatch, batch_id)
        assert batch is not None
        batch.status = "completed"
        batch.completed_at = batch.completed_at or datetime.now(UTC)
    return {
        "corpus_id": corpus_id,
        "batch_id": batch_id,
        "inserted": inserted,
        "unchanged": manifest["posting_count"] - inserted,
        "completed_postings": completed_count,
        "mention_occurrences": evidence_count,
        "status": "completed",
    }
