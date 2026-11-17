"""Validate private snapshots before transferring verified records to PostgreSQL."""

import hashlib
import json
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession

from skillgap.annotation.dataset import CanonicalVacancy, SplitAssignment
from skillgap.annotation.io import read_jsonl
from skillgap.annotation.taxonomy import TAXONOMY_VERSION, TECHNOLOGY_TERMS
from skillgap.database.models import Skill, SourceRecord, Vacancy
from skillgap.ingestion.manifest import sha256_file


def checked_vacancies(data_root: Path) -> tuple[list[CanonicalVacancy], str]:
    path = data_root / "processed" / "canonical_vacancies.jsonl"
    split = data_root / "annotations" / "frozen_alert_split.jsonl"
    digest = sha256_file(path)
    quality = json.loads(path.with_name("canonical_quality_report.json").read_text())
    manifest = json.loads(split.with_suffix(".jsonl.manifest.json").read_text())
    if (
        quality.get("canonical_sha256") != digest
        or manifest.get("split_sha256") != sha256_file(split)
        or quality.get("input_sha256", {}).get("split") != sha256_file(split)
    ):
        raise ValueError("Dataset or frozen split checksum mismatch; rebuild the verified dataset")
    assignments = read_jsonl(split, SplitAssignment)
    by_source = {row.message_key: row for row in assignments}
    if len(by_source) != len(assignments):
        raise ValueError("Duplicate frozen source assignments")
    rows = read_jsonl(path, CanonicalVacancy)
    if len({row.vacancy_key for row in rows}) != len(rows):
        raise ValueError("Duplicate canonical vacancy keys")
    for row in rows:
        assignment = by_source.get(row.source_message_key)
        if (
            row.partition == "holdout"
            or assignment is None
            or assignment.partition != row.partition
            or assignment.source_content_hash != row.source_content_hash
            or assignment.source_message_index != row.source_message_index
            or row.source_end_line < row.source_start_line
            or hashlib.sha256(row.description_text.encode()).hexdigest() != row.source_text_hash
        ):
            raise ValueError("Vacancy has invalid provenance, text, or a protected holdout source")
    if sha256_file(path) != digest:
        raise ValueError("Dataset changed during import validation; retry")
    return rows, digest


async def import_verified(session: AsyncSession, data_root: Path) -> dict[str, int | str]:
    rows, digest = checked_vacancies(data_root)
    inserted = existing = 0
    # Single transaction: a late conflict cannot leave a partially imported dataset.
    async with session.begin():
        for row in rows:
            source = await session.get(SourceRecord, row.source_message_key)
            source_values = {
                "content_hash": row.source_content_hash,
                "message_index": row.source_message_index,
                "observed_at": row.observed_at,
                "partition": row.partition,
            }
            if source is None:
                session.add(SourceRecord(message_key=row.source_message_key, **source_values))
                await session.flush()
            elif any(getattr(source, key) != value for key, value in source_values.items()):
                raise ValueError("An imported source has changed; existing records were preserved")
            current = await session.get(Vacancy, row.vacancy_key)
            if current is not None:
                if current.canonical != row.model_dump(mode="json"):
                    raise ValueError(
                        "An imported vacancy has changed; existing records were preserved"
                    )
                existing += 1
                continue
            session.add(
                Vacancy(
                    vacancy_key=row.vacancy_key,
                    source_message_key=row.source_message_key,
                    title=row.title,
                    description_text=row.description_text,
                    source_text_hash=row.source_text_hash,
                    partition=row.partition,
                    tech_relevance=row.tech_relevance,
                    exact_duplicate_of=row.exact_duplicate_of,
                    canonical=row.model_dump(mode="json"),
                    dataset_sha256=digest,
                )
            )
            inserted += 1
        for term in TECHNOLOGY_TERMS:
            skill = await session.get(Skill, (TAXONOMY_VERSION, term.id))
            values = {"name": term.name, "category": term.category, "kind": term.kind,
                      "aliases": term.aliases}
            if skill is None:
                session.add(Skill(taxonomy_version=TAXONOMY_VERSION, skill_id=term.id, **values))
            elif any(getattr(skill, key) != value for key, value in values.items()):
                raise ValueError("Taxonomy changed without a new version")
    return {"inserted": inserted, "unchanged": existing, "dataset_sha256": digest}
