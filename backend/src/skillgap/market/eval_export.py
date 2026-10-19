"""Export one completed, versioned extraction batch for a frozen held-out sample."""

import argparse
import asyncio
import hashlib
import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from skillgap.database.models import (
    MarketBatch,
    MarketExtraction,
    MarketPosting,
    MarketSkillEvidence,
)
from skillgap.database.session import SessionFactory, engine
from skillgap.ingestion.manifest import sha256_file

HEX = re.compile(r"[a-f0-9]{64}\Z")


def load_sample(sample_dir: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Verify the exact immutable test set before touching batch predictions."""
    manifest = json.loads((sample_dir / "manifest.json").read_text(encoding="utf-8"))
    sample_path = sample_dir / "sample.jsonl"
    if sha256_file(sample_path) != manifest.get("sample_sha256"):
        raise ValueError("Held-out sample checksum mismatch")
    with sample_path.open(encoding="utf-8") as handle:
        rows = [json.loads(line) for line in handle if line.strip()]
    keys = [row.get("posting_key") for row in rows]
    if (
        not isinstance(manifest.get("corpus_id"), str)
        or len(rows) != manifest.get("sample_count")
        or len(keys) != len(set(keys))
        or keys != manifest.get("heldout_posting_keys")
        or any(not isinstance(key, str) or not HEX.fullmatch(key) for key in keys)
    ):
        raise ValueError("Held-out sample manifest or posting keys differ")
    return manifest, rows


async def export_predictions(
    session: AsyncSession, sample_dir: Path, batch_id: str
) -> dict[str, Any]:
    """Fail closed on partial batches, mismatched text, or missing held-out postings."""
    if not HEX.fullmatch(batch_id):
        raise ValueError("Invalid extraction batch ID")
    manifest, rows = load_sample(sample_dir)
    batch = await session.get(MarketBatch, batch_id)
    if batch is None or batch.corpus_id != manifest["corpus_id"]:
        raise ValueError("Batch does not belong to the held-out corpus")
    if batch.status != "completed":
        raise ValueError("Complete the full extraction batch before held-out export")
    taxonomy_version = batch.config.get("taxonomy_version")
    if not isinstance(taxonomy_version, str) or not taxonomy_version:
        raise ValueError("Batch has no pinned taxonomy version")
    keys = [row["posting_key"] for row in rows]
    postings = {row.posting_key: row for row in await session.scalars(
        select(MarketPosting).where(
            MarketPosting.corpus_id == manifest["corpus_id"],
            MarketPosting.posting_key.in_(keys),
        )
    )}
    extractions = {row.posting_key: row for row in await session.scalars(
        select(MarketExtraction).where(
            MarketExtraction.batch_id == batch_id,
            MarketExtraction.posting_key.in_(keys),
        )
    )}
    evidence: dict[str, list[MarketSkillEvidence]] = defaultdict(list)
    for mention in await session.scalars(
        select(MarketSkillEvidence).where(
            MarketSkillEvidence.batch_id == batch_id,
            MarketSkillEvidence.posting_key.in_(keys),
        ).order_by(MarketSkillEvidence.posting_key, MarketSkillEvidence.start_char)
    ):
        evidence[mention.posting_key].append(mention)
    if len(postings) != len(rows) or len(extractions) != len(rows):
        raise ValueError("Completed batch is missing a held-out posting or extraction")
    exported: list[dict[str, Any]] = []
    for row in rows:
        key = row["posting_key"]
        text = row["description_text"]
        source_hash = hashlib.sha256(text.encode()).hexdigest()
        if postings[key].text_sha256 != source_hash or postings[key].description_text != text:
            raise ValueError(f"Frozen source text differs for {key}")
        mentions = evidence[key]
        if len(mentions) != extractions[key].mention_count:
            raise ValueError(f"Evidence count differs for {key}")
        previous_end = 0
        for mention in mentions:
            if (
                mention.start_char < previous_end
                or not mention.start_char < mention.end_char <= len(text)
                or text[mention.start_char:mention.end_char] != mention.surface
                or mention.taxonomy_version != taxonomy_version
            ):
                raise ValueError(f"Invalid versioned evidence span for {key}")
            previous_end = mention.end_char
        exported.append({
            "posting_key": key,
            "source_text_hash": source_hash,
            "batch_id": batch_id,
            "taxonomy_version": taxonomy_version,
            "mentions": [{
                "start_char": mention.start_char,
                "end_char": mention.end_char,
                "surface": mention.surface,
                "skill_id": mention.skill_id,
            } for mention in mentions],
        })
    output = sample_dir / f"predictions-{batch_id}.jsonl"
    content = "".join(json.dumps(row, sort_keys=True, ensure_ascii=False) + "\n"
                      for row in exported)
    if output.exists():
        if output.read_text(encoding="utf-8") != content:
            raise ValueError("Existing versioned held-out export differs")
    else:
        output.write_text(content, encoding="utf-8")
    return {
        "predictions_file": str(output),
        "predictions_sha256": sha256_file(output),
        "sample_id": manifest["sample_id"],
        "batch_id": batch_id,
        "taxonomy_version": taxonomy_version,
        "postings": len(exported),
        "zero_prediction_postings": sum(not row["mentions"] for row in exported),
    }


async def _run(sample_dir: Path, batch_id: str) -> dict[str, Any]:
    try:
        async with SessionFactory() as session:
            return await export_predictions(session, sample_dir, batch_id)
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sample-dir", type=Path, required=True)
    parser.add_argument("--batch-id", required=True)
    args = parser.parse_args()
    print(json.dumps(asyncio.run(_run(args.sample_dir, args.batch_id)), indent=2))


if __name__ == "__main__":
    main()
