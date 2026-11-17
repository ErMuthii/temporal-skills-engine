"""The exact vocabulary behind each extraction batch, so new text matches it identically.

A batch records only its taxonomy version and hash. Matching a CV against the batch needs
the same terms, aliases and case rules, so the full document is stored once per version
and checked against the batch's hash before use.
"""

from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession

from skillgap.annotation.taxonomy import TechnologyVocabulary
from skillgap.database.models import MarketBatch, SkillVocabulary
from skillgap.market.corpus import digest_json


class VocabularyUnavailable(ValueError):
    """The batch's vocabulary is not stored, or the stored copy does not match the batch."""


def vocabulary_digest(vocabulary: TechnologyVocabulary) -> str:
    # The same fingerprint extraction batches record in config["taxonomy_sha256"].
    return digest_json(vocabulary.model_dump(mode="json"))


async def register_vocabulary(
    session: AsyncSession, vocabulary: TechnologyVocabulary
) -> dict[str, str]:
    digest = vocabulary_digest(vocabulary)
    row = await session.get(SkillVocabulary, vocabulary.version)
    if row is None:
        session.add(SkillVocabulary(
            taxonomy_version=vocabulary.version,
            taxonomy_sha256=digest,
            document=vocabulary.model_dump(mode="json"),
            registered_at=datetime.now(UTC),
        ))
        await session.flush()
    elif row.taxonomy_sha256 != digest:
        raise ValueError(f"{vocabulary.version} is already stored with different contents")
    return {"taxonomy_version": vocabulary.version, "taxonomy_sha256": digest}


def read_vocabulary_file(path: Path) -> TechnologyVocabulary:
    return TechnologyVocabulary.model_validate_json(path.read_text(encoding="utf-8"))


async def batch_vocabulary(session: AsyncSession, batch_id: str) -> TechnologyVocabulary:
    batch = await session.get(MarketBatch, batch_id)
    if batch is None:
        raise ValueError("Extraction batch not found")
    version = batch.config.get("taxonomy_version")
    expected = batch.config.get("taxonomy_sha256")
    row = await session.get(SkillVocabulary, version) if version else None
    if row is None:
        raise VocabularyUnavailable(
            f"The vocabulary {version} used by this batch is not stored. Register its "
            "snapshot with make vocab-register TAXONOMY=<path to taxonomy.json>."
        )
    vocabulary = TechnologyVocabulary.model_validate(row.document)
    if vocabulary_digest(vocabulary) != row.taxonomy_sha256 or row.taxonomy_sha256 != expected:
        raise VocabularyUnavailable(
            f"The stored vocabulary {version} does not match the one this batch was extracted with"
        )
    return vocabulary
