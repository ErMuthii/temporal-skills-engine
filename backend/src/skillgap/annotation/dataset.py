"""Freeze leakage-safe alert partitions and build human-verified vacancy rows."""

from __future__ import annotations

import hashlib
import json
import random
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from skillgap.annotation.io import read_jsonl, write_json, write_jsonl
from skillgap.annotation.models import AlertAnnotation, SampleItem
from skillgap.ingestion.manifest import sha256_file, utc_now
from skillgap.preprocessing.models import QuarantineRecord, StagedEmailAlertInput, VacancyCandidate

Partition = Literal["train_pool", "development", "holdout"]


class SplitAssignment(BaseModel):
    """An immutable, source-bound assignment; no alert text is included."""

    model_config = ConfigDict(extra="forbid", strict=True)

    schema_version: Literal["alert-split/v1"] = "alert-split/v1"
    message_key: str
    source_content_hash: str
    source_message_index: int = Field(ge=1)
    source_year: str
    partition: Partition


class CanonicalVacancy(BaseModel):
    """A reviewed source span, never a splitter prediction."""

    model_config = ConfigDict(extra="forbid", strict=True)

    schema_version: Literal["canonical-vacancy/v1"] = "canonical-vacancy/v1"
    vacancy_key: str
    source_message_key: str
    source_content_hash: str
    source_message_index: int = Field(ge=1)
    source_start_line: int = Field(ge=1)
    source_end_line: int = Field(ge=1)
    source_text_hash: str
    partition: Partition
    review_status: Literal["human_verified"] = "human_verified"
    annotated_at: str
    observed_at: str | None
    posting_date: str | None
    posting_date_basis: Literal["explicit_in_alert", "unknown"]
    title: str
    description_text: str
    tech_relevance: Literal["yes", "no", "unclear"]
    market_scope: Literal["kenya", "remote_eligible", "outside_kenya", "unclear"]
    market_scope_basis: Literal[
        "explicit_in_role", "explicit_in_alert", "source_curation", "unknown", "legacy_unspecified"
    ]
    exact_duplicate_of: str | None = None


def _unique[T: BaseModel](rows: list[T], field: str) -> dict[str, T]:
    result = {getattr(row, field): row for row in rows}
    if len(result) != len(rows):
        raise ValueError(f"Duplicate {field} values")
    return result


def _source_data(
    alerts_path: Path, candidates_path: Path, quarantine_path: Path
) -> tuple[dict[str, StagedEmailAlertInput], list[VacancyCandidate]]:
    alerts = _unique(read_jsonl(alerts_path, StagedEmailAlertInput), "message_key")
    candidates = read_jsonl(candidates_path, VacancyCandidate)
    quarantined = {
        row.source_message_key
        for row in read_jsonl(quarantine_path, QuarantineRecord)
        if row.source_message_key
    }
    if quarantined - alerts.keys():
        raise ValueError("Quarantine references a missing alert")
    usable = {key: alert for key, alert in alerts.items() if key not in quarantined}
    by_key = Counter(candidate.source_message_key for candidate in candidates)
    if set(by_key) != set(usable):
        raise ValueError("Candidates must cover exactly the usable alerts")
    if len({row.candidate_key for row in candidates}) != len(candidates):
        raise ValueError("Duplicate candidate keys")
    return usable, candidates


def _groups(
    alerts: dict[str, StagedEmailAlertInput], candidates: list[VacancyCandidate]
) -> list[list[str]]:
    """Keep exact repeated emails and candidate text in the same partition."""

    parent = {key: key for key in alerts}

    def find(key: str) -> str:
        while parent[key] != key:
            parent[key] = parent[parent[key]]
            key = parent[key]
        return key

    def union(a: str, b: str) -> None:
        parent[find(b)] = find(a)

    seen: dict[tuple[str, str], str] = {}
    for key, alert in sorted(alerts.items()):
        token = ("alert", alert.content_hash)
        if token in seen:
            union(key, seen[token])
        seen[token] = key
    for candidate in candidates:
        token = ("candidate", candidate.text_hash)
        key = candidate.source_message_key
        if token in seen:
            union(key, seen[token])
        seen[token] = key
    grouped: dict[str, list[str]] = defaultdict(list)
    for key in sorted(alerts):
        grouped[find(key)].append(key)
    return list(grouped.values())


def freeze_split(
    alerts_path: Path,
    candidates_path: Path,
    quarantine_path: Path,
    development_sample_path: Path,
    output_path: Path,
    *,
    holdout_target: int = 40,
    seed: int = 2026,
) -> dict[str, object]:
    """Freeze a seeded holdout before further tuning; never overwrite it."""

    if holdout_target < 1:
        raise ValueError("holdout_target must be positive")
    manifest_path = output_path.with_suffix(f"{output_path.suffix}.manifest.json")
    inputs = (alerts_path, candidates_path, quarantine_path, development_sample_path)
    if output_path.resolve() in {path.resolve() for path in inputs}:
        raise ValueError("Split output must differ from its inputs")
    if output_path.exists() or manifest_path.exists():
        raise ValueError("Frozen split already exists; it will not be overwritten")
    alerts, candidates = _source_data(alerts_path, candidates_path, quarantine_path)
    sample = _unique(read_jsonl(development_sample_path, SampleItem), "message_key")
    if not sample or set(sample) - alerts.keys():
        raise ValueError("Development sample must contain usable source alerts")
    for key, item in sample.items():
        if item.source_content_hash != alerts[key].content_hash:
            raise ValueError("Development sample refers to changed source content")

    groups = _groups(alerts, candidates)
    development_keys = set(sample)
    for group in groups:
        if development_keys.intersection(group):
            development_keys.update(group)
    eligible = [group for group in groups if not development_keys.intersection(group)]
    eligible_count = sum(map(len, eligible))
    if eligible_count <= holdout_target:
        raise ValueError("Holdout target leaves no separate training pool")

    # Stratify by year and current candidate layout, then randomly choose within bins.
    candidate_count = Counter(row.source_message_key for row in candidates)
    bins: dict[tuple[str, str], list[list[str]]] = defaultdict(list)
    for group in eligible:
        anchor = alerts[group[0]]
        year = anchor.sent_at[:4] if anchor.sent_at else "unknown"
        layout = "multi" if candidate_count[group[0]] > 1 else "single"
        bins[(year, layout)].append(group)
    rng = random.Random(seed)
    for bucket in bins.values():
        bucket.sort(key=lambda group: group[0])
        rng.shuffle(bucket)
    target = min(holdout_target, eligible_count - 1)
    desired = {
        name: target * sum(map(len, bucket)) / eligible_count for name, bucket in bins.items()
    }
    selected: Counter[tuple[str, str]] = Counter()
    holdout_keys: set[str] = set()
    while len(holdout_keys) < target:
        options = [
            name
            for name, bucket in bins.items()
            if any(len(group) <= target - len(holdout_keys) for group in bucket)
        ]
        if not options:
            break
        name = max(options, key=lambda key: (desired[key] - selected[key], key))
        group_index = next(
            index
            for index, group in enumerate(bins[name])
            if len(group) <= target - len(holdout_keys)
        )
        group = bins[name].pop(group_index)
        holdout_keys.update(group)
        selected[name] += len(group)
    if len(holdout_keys) != target:
        raise ValueError("Could not fill holdout without breaking duplicate groups")

    rows = [
        SplitAssignment(
            message_key=key,
            source_content_hash=alert.content_hash,
            source_message_index=alert.source_message_index,
            source_year=alert.sent_at[:4] if alert.sent_at else "unknown",
            partition=(
                "development"
                if key in development_keys
                else "holdout"
                if key in holdout_keys
                else "train_pool"
            ),
        )
        for key, alert in sorted(alerts.items(), key=lambda pair: pair[1].source_message_index)
    ]
    write_jsonl(output_path, rows)
    counts = Counter(row.partition for row in rows)
    manifest: dict[str, object] = {
        "schema_version": "alert-split-manifest/v1",
        "created_at": utc_now().isoformat(),
        "seed": seed,
        "holdout_target": holdout_target,
        "input_sha256": {
            "alerts": sha256_file(alerts_path),
            "candidates": sha256_file(candidates_path),
            "quarantine": sha256_file(quarantine_path),
            "development_sample": sha256_file(development_sample_path),
        },
        "split_sha256": sha256_file(output_path),
        "counts": dict(counts),
        "holdout_years": dict(
            Counter(row.source_year for row in rows if row.partition == "holdout")
        ),
        "duplicate_group_count": sum(len(group) > 1 for group in groups),
        "notes": [
            "Existing review sample is development, including exact duplicates linked to it.",
            "Holdout is frozen and unlabelled; do not tune rules or models against its labels.",
            "Exact hashes are grouped; near duplicates still require a separate audit.",
        ],
    }
    write_json(manifest_path, manifest)
    return {"split_file": str(output_path), "manifest_file": str(manifest_path), **manifest}


def build_canonical_dataset(
    alerts_path: Path,
    candidates_path: Path,
    quarantine_path: Path,
    split_path: Path,
    labels_path: Path,
    output_path: Path,
    report_path: Path,
    *,
    additional_labels_paths: tuple[Path, ...] = (),
) -> dict[str, object]:
    """Export only complete human-reviewed roles and aggregate readiness metrics."""

    paths = (
        alerts_path,
        candidates_path,
        quarantine_path,
        split_path,
        labels_path,
        *additional_labels_paths,
    )
    if len({path.resolve() for path in (*paths, output_path, report_path)}) != len(paths) + 2:
        raise ValueError("All inputs and outputs must use separate paths")
    split_manifest_path = split_path.with_suffix(f"{split_path.suffix}.manifest.json")
    with split_manifest_path.open(encoding="utf-8") as stream:
        split_manifest = json.load(stream)
    if not isinstance(split_manifest, dict) or not isinstance(
        split_manifest.get("input_sha256"), dict
    ):
        raise ValueError("Frozen split manifest is invalid")
    if split_manifest.get("schema_version") != "alert-split-manifest/v1" or split_manifest.get(
        "split_sha256"
    ) != sha256_file(split_path):
        raise ValueError("Frozen split checksum does not match its manifest")
    for name, path in (
        ("alerts", alerts_path),
        ("candidates", candidates_path),
        ("quarantine", quarantine_path),
    ):
        if split_manifest.get("input_sha256", {}).get(name) != sha256_file(path):
            raise ValueError(f"Staged {name} differ from the frozen split source")
    alerts, candidates = _source_data(alerts_path, candidates_path, quarantine_path)
    split_rows = _unique(read_jsonl(split_path, SplitAssignment), "message_key")
    if set(split_rows) != set(alerts):
        raise ValueError("Frozen split does not cover exactly the usable alerts")
    for key, row in split_rows.items():
        if row.source_content_hash != alerts[key].content_hash:
            raise ValueError("Frozen split refers to changed source content")
        if row.source_message_index != alerts[key].source_message_index:
            raise ValueError("Frozen split refers to a changed source index")
    for group in _groups(alerts, candidates):
        if len({split_rows[key].partition for key in group}) != 1:
            raise ValueError("An exact duplicate crosses frozen partitions")
    labels = _unique(read_jsonl(labels_path, AlertAnnotation), "message_key")
    for extra_path in additional_labels_paths:
        extra = _unique(read_jsonl(extra_path, AlertAnnotation), "message_key")
        if set(extra) & labels.keys():
            raise ValueError("Duplicate label across review queues")
        if any(key not in split_rows or split_rows[key].partition != "train_pool" for key in extra):
            raise ValueError("Additional labels must belong only to the frozen training pool")
        labels.update(extra)
    if set(labels) - split_rows.keys():
        raise ValueError("A label refers to an alert outside the frozen split")
    if any(split_rows[key].partition == "holdout" for key in labels):
        raise ValueError("Holdout labels must not enter the development dataset")

    rows: list[CanonicalVacancy] = []
    decisions: Counter[str] = Counter()
    for key, label in labels.items():
        alert = alerts[key]
        if label.source_content_hash != alert.content_hash:
            raise ValueError("Label refers to changed source content")
        decisions[label.decision] += 1
        if label.decision != "job_alert":
            continue
        lines = alert.text.splitlines()
        for vacancy in label.vacancies:
            if vacancy.end_line > len(lines):
                raise ValueError("Label span exceeds source alert")
            description = "\n".join(lines[vacancy.start_line - 1 : vacancy.end_line]).strip()
            if not description:
                raise ValueError("Human-reviewed vacancy span is empty")
            digest = hashlib.sha256(description.encode("utf-8")).hexdigest()
            key_material = f"{key}:{vacancy.start_line}:{vacancy.end_line}"
            rows.append(
                CanonicalVacancy(
                    vacancy_key=hashlib.sha256(key_material.encode("utf-8")).hexdigest(),
                    source_message_key=key,
                    source_content_hash=alert.content_hash,
                    source_message_index=alert.source_message_index,
                    source_start_line=vacancy.start_line,
                    source_end_line=vacancy.end_line,
                    source_text_hash=digest,
                    partition=split_rows[key].partition,
                    annotated_at=label.annotated_at,
                    observed_at=alert.sent_at,
                    posting_date=(
                        vacancy.posting_date.isoformat() if vacancy.posting_date else None
                    ),
                    posting_date_basis=vacancy.posting_date_basis,
                    title=vacancy.title,
                    description_text=description,
                    tech_relevance=vacancy.tech_relevance,
                    market_scope=vacancy.market_scope,
                    market_scope_basis=vacancy.market_scope_basis,
                )
            )
    rows.sort(key=lambda row: (row.source_message_index, row.source_start_line))
    seen_text: dict[str, CanonicalVacancy] = {}
    for vacancy_row in rows:
        normalized = re.sub(r"\s+", " ", vacancy_row.description_text).strip().casefold()
        fingerprint = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
        if fingerprint in seen_text:
            first = seen_text[fingerprint]
            if first.partition != vacancy_row.partition:
                raise ValueError("Human-reviewed duplicate text crosses frozen partitions")
            vacancy_row.exact_duplicate_of = first.vacancy_key
        else:
            seen_text[fingerprint] = vacancy_row
    write_jsonl(output_path, rows)

    report: dict[str, object] = {
        "schema_version": "canonical-quality-report/v1",
        "generated_at": utc_now().isoformat(),
        "input_sha256": {
            "alerts": sha256_file(alerts_path),
            "candidates": sha256_file(candidates_path),
            "quarantine": sha256_file(quarantine_path),
            "split": sha256_file(split_path),
            "labels": sha256_file(labels_path),
            **{
                f"additional_labels_{index}": sha256_file(path)
                for index, path in enumerate(additional_labels_paths)
            },
        },
        "canonical_sha256": sha256_file(output_path),
        "usable_alerts": len(alerts),
        "partition_alerts": dict(Counter(row.partition for row in split_rows.values())),
        "label_decisions": dict(decisions),
        "never_labelled_alerts": len(alerts) - len(labels),
        "without_completed_decision": len(alerts) - decisions["job_alert"] - decisions["not_job"],
        "human_verified_vacancies": len(rows),
        "unique_exact_text_vacancies": len(rows)
        - sum(row.exact_duplicate_of is not None for row in rows),
        "exact_duplicate_vacancies": sum(row.exact_duplicate_of is not None for row in rows),
        "tech_relevance": dict(Counter(row.tech_relevance for row in rows)),
        "market_scope_basis": dict(Counter(row.market_scope_basis for row in rows)),
        "explicit_posting_dates": sum(row.posting_date is not None for row in rows),
        "observed_at_available": sum(row.observed_at is not None for row in rows),
        "candidate_count_not_ground_truth": len(candidates),
        "skill_annotations_included": False,
        "ready_for_skill_model_training": False,
        "limitations": [
            "Only human-reviewed role spans are canonical; unreviewed candidates are excluded.",
            "The reviewed development sample was enriched and is not archive-representative.",
            "Observed email time is not necessarily the original job posting time.",
            "Source-curated Kenyan relevance is not verified work location.",
            "Exact-text deduplication does not resolve near duplicates or reposts.",
            "Skill-span labels are stored separately and are not yet a model-training export.",
        ],
    }
    write_json(report_path, report)
    return {"dataset_file": str(output_path), "report_file": str(report_path), **report}
