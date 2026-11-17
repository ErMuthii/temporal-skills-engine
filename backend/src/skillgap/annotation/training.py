"""Append-only review batches drawn exclusively from the frozen training pool."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from skillgap.annotation.dataset import SplitAssignment, _groups, _source_data, _unique
from skillgap.annotation.io import read_jsonl, write_json, write_jsonl
from skillgap.annotation.models import SampleItem
from skillgap.annotation.sampling import _select_across_years
from skillgap.ingestion.manifest import sha256_file, utc_now


def checked_training_sample(data_root: Path) -> list[SampleItem]:
    """Fail closed when a queue, partition, or frozen source has changed."""
    sample_path = data_root / "annotations" / "train_review_sample.jsonl"
    manifest_path = sample_path.with_suffix(".jsonl.manifest.json")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    hashes, assignments, _items = _population(data_root)
    if manifest.get("input_sha256") != hashes:
        raise ValueError("Training queue sources differ from the frozen batch")
    if manifest.get("sample_sha256") != sha256_file(sample_path):
        raise ValueError("Training queue checksum differs from its manifest")
    sample = read_jsonl(sample_path, SampleItem)
    _unique(sample, "message_key")
    for item in sample:
        assignment = assignments.get(item.message_key)
        if assignment is None or (
            assignment.partition != "train_pool"
            or assignment.source_content_hash != item.source_content_hash
            or assignment.source_message_index != item.source_message_index
            or assignment.source_year != item.source_year
        ):
            raise ValueError("Training queue item is outside its frozen training source")
    return sample


def _population(
    data_root: Path,
) -> tuple[dict[str, str], dict[str, SplitAssignment], list[SampleItem]]:
    paths = {
        "alerts": data_root / "staging" / "job_alert_emails.jsonl",
        "candidates": data_root / "processed" / "vacancy_candidates.jsonl",
        "quarantine": data_root / "staging" / "quarantined_email_alerts.jsonl",
        "development_sample": data_root / "annotations" / "review_sample.jsonl",
    }
    split_path = data_root / "annotations" / "frozen_alert_split.jsonl"
    hashes = {name: sha256_file(path) for name, path in paths.items()}
    frozen = json.loads(split_path.with_suffix(".jsonl.manifest.json").read_text(encoding="utf-8"))
    if (
        frozen.get("schema_version") != "alert-split-manifest/v1"
        or frozen.get("input_sha256") != hashes
        or frozen.get("split_sha256") != sha256_file(split_path)
    ):
        raise ValueError("Frozen split or input checksums changed; do not resample")
    hashes["split"] = sha256_file(split_path)
    alerts, candidates = _source_data(paths["alerts"], paths["candidates"], paths["quarantine"])
    assignments = _unique(read_jsonl(split_path, SplitAssignment), "message_key")
    if set(assignments) != set(alerts):
        raise ValueError("Frozen split does not cover exactly the usable alerts")
    for key, assignment in assignments.items():
        if (
            assignment.source_content_hash != alerts[key].content_hash
            or assignment.source_message_index != alerts[key].source_message_index
        ):
            raise ValueError("Frozen assignment differs from its source")
    counts = Counter(row.source_message_key for row in candidates)
    fallback = {
        row.source_message_key for row in candidates if row.split_method == "single_alert_fallback"
    }
    population: list[SampleItem] = []
    for group in _groups(alerts, candidates):
        if len({assignments[key].partition for key in group}) != 1:
            raise ValueError("Exact duplicate group crosses frozen partitions")
        key = min(group)
        row = assignments[key]
        if row.partition != "train_pool":
            continue
        population.append(
            SampleItem(
                message_key=key,
                source_content_hash=row.source_content_hash,
                source_message_index=row.source_message_index,
                source_year=row.source_year,
                stratum="explicit_multi"
                if counts[key] > 1
                else "fallback"
                if key in fallback
                else "explicit_single",
                predicted_count=counts[key],
            )
        )
    return hashes, assignments, population


def create_training_sample(
    data_root: Path, *, target: int = 20, seed: int = 2026
) -> dict[str, object]:
    """Reuse or extend a batch, never replace review history or expose holdout."""
    if target < 1:
        raise ValueError("target must be positive")
    hashes, _assignments, population = _population(data_root)
    sample_path = data_root / "annotations" / "train_review_sample.jsonl"
    manifest_path = sample_path.with_suffix(".jsonl.manifest.json")
    existing: list[SampleItem] = []
    if sample_path.exists() or manifest_path.exists():
        existing = checked_training_sample(data_root)
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest.get("seed") != seed or target < len(existing):
            raise ValueError("Cannot change batch seed or shrink an existing review queue")
        if target == len(existing):
            return {"selected": len(existing), "reused": True, "sample_file": str(sample_path)}
    if target > len(population):
        raise ValueError("Target exceeds the distinct frozen training groups")
    existing_keys = {row.message_key for row in existing}
    additions = _select_across_years(
        [row for row in population if row.message_key not in existing_keys],
        target - len(existing),
        seed,
    )
    selected = [*existing, *additions]
    write_jsonl(sample_path, selected)
    write_json(
        manifest_path,
        {
            "schema_version": "training-review-batch/v1",
            "created_at": utc_now().isoformat(),
            "seed": seed,
            "input_sha256": hashes,
            "sample_sha256": sha256_file(sample_path),
            "selected": len(selected),
            "distinct_training_groups": len(population),
            "sample_years": dict(Counter(row.source_year for row in selected)),
            "note": (
                "One email per exact-duplicate group; year-balanced, not market representative."
            ),
        },
    )
    labels_path = data_root / "annotations" / "train_alert_labels.jsonl"
    if not labels_path.exists():
        write_jsonl(labels_path, [])
    return {
        "selected": len(selected),
        "added": len(additions),
        "reused": False,
        "sample_file": str(sample_path),
    }
