"""Backfill stated curation evidence while preserving a private label snapshot."""

from __future__ import annotations

import shutil
from collections import Counter
from pathlib import Path

from skillgap.annotation.io import read_jsonl, write_jsonl
from skillgap.annotation.models import AlertAnnotation, VacancyLabel
from skillgap.ingestion.manifest import sha256_file


def backfill_scope_basis(
    labels_path: Path,
    *,
    backup_path: Path,
    apply: bool = False,
) -> dict[str, object]:
    """Mark legacy Kenya labels as source-curated, never as explicit locations."""

    if labels_path.resolve() == backup_path.resolve():
        raise ValueError("Backup path must differ from labels path")
    labels = read_jsonl(labels_path, AlertAnnotation)
    if not labels or len({row.message_key for row in labels}) != len(labels):
        raise ValueError("Labels must be non-empty and have unique message keys")
    original_hash = sha256_file(labels_path)
    counts: Counter[str] = Counter()
    migrated: list[AlertAnnotation] = []
    for label in labels:
        vacancies: list[VacancyLabel] = []
        for vacancy in label.vacancies:
            basis = vacancy.market_scope_basis
            if basis == "legacy_unspecified" and vacancy.market_scope == "kenya":
                basis = "source_curation"
                counts["kenya_to_source_curation"] += 1
            elif basis == "legacy_unspecified" and vacancy.market_scope == "unclear":
                basis = "unknown"
                counts["unclear_to_unknown"] += 1
            elif basis == "legacy_unspecified":
                counts["other_legacy_unmodified"] += 1
            vacancies.append(
                VacancyLabel.model_validate(
                    {**vacancy.model_dump(mode="json"), "market_scope_basis": basis}
                )
            )
        migrated.append(
            AlertAnnotation.model_validate(
                {
                    **label.model_dump(mode="json"),
                    "vacancies": [vacancy.model_dump(mode="json") for vacancy in vacancies],
                }
            )
        )
    if apply:
        if backup_path.exists():
            raise ValueError("Backup already exists; refusing to overwrite it")
        backup_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(labels_path, backup_path)
        if sha256_file(backup_path) != original_hash:
            raise ValueError("Backup checksum did not match the original labels")
        if sha256_file(labels_path) != original_hash:
            raise ValueError("Labels changed during migration; original backup was kept")
        write_jsonl(labels_path, migrated)
    return {
        "applied": apply,
        "labelled_alerts": len(labels),
        "changes": dict(counts),
        "original_sha256": original_hash,
        "backup_file": str(backup_path) if apply else None,
        "result_sha256": sha256_file(labels_path) if apply else None,
        "interpretation": (
            "Source curation records university-curated Kenyan relevance, "
            "not an explicitly stated role location."
        ),
    }
