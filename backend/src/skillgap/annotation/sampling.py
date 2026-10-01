"""Reproducible, stratified selection of alerts for human review."""

from __future__ import annotations

import random
from collections import Counter, defaultdict
from pathlib import Path
from typing import Literal

from skillgap.annotation.io import read_jsonl, write_json, write_jsonl
from skillgap.annotation.models import SampleItem
from skillgap.ingestion.manifest import sha256_file, utc_now
from skillgap.preprocessing.models import QuarantineRecord, StagedEmailAlertInput, VacancyCandidate


def _unique_by_key(items: list[StagedEmailAlertInput]) -> dict[str, StagedEmailAlertInput]:
    by_key = {item.message_key: item for item in items}
    if len(by_key) != len(items):
        raise ValueError("Staging input contains duplicate message keys")
    return by_key


def _select_across_years(items: list[SampleItem], count: int, seed: int) -> list[SampleItem]:
    """Round-robin seeded year buckets to avoid a recent-year-only sample."""

    rng = random.Random(seed)
    buckets: dict[str, list[SampleItem]] = defaultdict(list)
    for item in items:
        buckets[item.source_year].append(item)
    for year in buckets:
        buckets[year].sort(key=lambda item: item.message_key)
        rng.shuffle(buckets[year])

    selected: list[SampleItem] = []
    while len(selected) < count and any(buckets.values()):
        for year in sorted(buckets):
            if buckets[year] and len(selected) < count:
                selected.append(buckets[year].pop())
    return selected


def create_sample(
    alerts_path: Path,
    candidates_path: Path,
    quarantine_path: Path,
    output_path: Path,
    *,
    target: int = 60,
    seed: int = 42,
    overwrite: bool = False,
) -> dict[str, object]:
    """Select explicit cases plus a year-balanced sample of fallback cases."""

    if target < 1:
        raise ValueError("target must be at least 1")
    manifest_path = output_path.with_suffix(f"{output_path.suffix}.manifest.json")
    if not overwrite and (output_path.exists() or manifest_path.exists()):
        raise ValueError("sample output already exists; use --force to replace it")
    if output_path.resolve() in {
        alerts_path.resolve(),
        candidates_path.resolve(),
        quarantine_path.resolve(),
    }:
        raise ValueError("sample output must differ from source files")

    alerts = _unique_by_key(read_jsonl(alerts_path, StagedEmailAlertInput))
    candidates = read_jsonl(candidates_path, VacancyCandidate)
    quarantine = read_jsonl(quarantine_path, QuarantineRecord)
    quarantined_keys = {row.source_message_key for row in quarantine if row.source_message_key}

    by_alert: dict[str, list[VacancyCandidate]] = defaultdict(list)
    for candidate in candidates:
        if candidate.source_message_key not in alerts:
            raise ValueError("Candidate references a missing staged alert")
        by_alert[candidate.source_message_key].append(candidate)

    population: list[SampleItem] = []
    for message_key, alert in alerts.items():
        if message_key in quarantined_keys:
            continue
        predicted = by_alert.get(message_key)
        if not predicted:
            raise ValueError("Usable staged alert has no vacancy candidate")
        methods = {candidate.split_method for candidate in predicted}
        stratum: Literal["explicit_multi", "explicit_single", "fallback"]
        if len(predicted) > 1:
            stratum = "explicit_multi"
        elif methods == {"single_alert_fallback"}:
            stratum = "fallback"
        else:
            stratum = "explicit_single"
        population.append(
            SampleItem(
                message_key=message_key,
                source_content_hash=alert.content_hash,
                source_message_index=alert.source_message_index,
                source_year=alert.sent_at[:4] if alert.sent_at else "unknown",
                stratum=stratum,
                predicted_count=len(predicted),
            )
        )

    explicit = [item for item in population if item.stratum != "fallback"]
    fallback = [item for item in population if item.stratum == "fallback"]
    chosen_explicit = _select_across_years(explicit, min(target, len(explicit)), seed)
    chosen_fallback = _select_across_years(fallback, target - len(chosen_explicit), seed + 1)
    selected = sorted(
        [*chosen_explicit, *chosen_fallback],
        key=lambda item: (item.source_year, item.source_message_index),
    )
    if len(selected) != min(target, len(population)):
        raise ValueError("Could not fill requested sample from eligible alerts")

    write_jsonl(output_path, selected)
    manifest = {
        "schema_version": "annotation-sample-manifest/v1",
        "created_at": utc_now().isoformat(),
        "seed": seed,
        "target": target,
        "source_files": {
            "alerts": {"name": alerts_path.name, "sha256": sha256_file(alerts_path)},
            "candidates": {"name": candidates_path.name, "sha256": sha256_file(candidates_path)},
            "quarantine": {"name": quarantine_path.name, "sha256": sha256_file(quarantine_path)},
        },
        "population_counts": dict(Counter(item.stratum for item in population)),
        "sample_counts": dict(Counter(item.stratum for item in selected)),
        "sample_years": dict(Counter(item.source_year for item in selected)),
        "quarantined_alerts": len(quarantined_keys),
        "note": (
            "Explicit-heading alerts are enriched; unweighted sample metrics "
            "do not represent the full archive."
        ),
    }
    write_json(manifest_path, manifest)
    return {
        "sample_file": str(output_path),
        "manifest_file": str(manifest_path),
        "selected": len(selected),
        "sample_counts": manifest["sample_counts"],
        "sample_years": manifest["sample_years"],
        "quarantined_alerts_to_review_separately": len(quarantined_keys),
    }
