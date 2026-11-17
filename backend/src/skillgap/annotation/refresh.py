"""Rebuild in a private snapshot and reconcile source-bound labels without mutations."""

from __future__ import annotations

import hashlib
import json
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

from skillgap.annotation.dataset import CanonicalVacancy, SplitAssignment, build_canonical_dataset
from skillgap.annotation.evaluation import evaluate_sample
from skillgap.annotation.io import read_jsonl, write_json, write_jsonl
from skillgap.annotation.models import AlertAnnotation, SampleItem
from skillgap.annotation.skills import SkillAnnotation, SkillSuggestionSet
from skillgap.annotation.taxonomy import VOCABULARY
from skillgap.ingestion.manifest import sha256_file
from skillgap.preprocessing.models import StagedEmailAlertInput
from skillgap.preprocessing.vacancy_splitter import BOUNDARY_VERSION, split_alert


def _inputs(root: Path) -> dict[str, str | None]:
    names = [
        "staging/job_alert_emails.jsonl",
        "staging/quarantined_email_alerts.jsonl",
        "processed/vacancy_candidates.jsonl",
        "processed/canonical_vacancies.jsonl",
        "processed/canonical_quality_report.json",
        "annotations/frozen_alert_split.jsonl",
        "annotations/frozen_alert_split.jsonl.manifest.json",
        "annotations/review_sample.jsonl",
        "annotations/alert_labels.jsonl",
        "annotations/train_alert_labels.jsonl",
        "annotations/skill_labels.jsonl",
        "annotations/train_skill_labels.jsonl",
        "annotations/skill_suggestions.jsonl",
        "annotations/train_skill_suggestions.jsonl",
    ]
    result = {name: sha256_file(root / name) if (root / name).exists() else None for name in names}
    result["taxonomy"] = hashlib.sha256(VOCABULARY.model_dump_json().encode()).hexdigest()
    return result


def _eligible(row: CanonicalVacancy) -> bool:
    return row.partition != "holdout" and row.tech_relevance == "yes" and not row.exact_duplicate_of


def _reconcile(root: Path, proposed: dict[str, CanonicalVacancy]) -> dict[str, Any]:
    issues: list[dict[str, Any]] = []
    counts: Counter[str] = Counter()
    for prefix, partition in (("", "development"), ("train_", "train_pool")):
        label_path = root / f"annotations/{prefix}skill_labels.jsonl"
        label_rows = read_jsonl(label_path, SkillAnnotation) if label_path.exists() else []
        labels = {row.vacancy_key: row for row in label_rows}
        for suffix in ("skill_labels", "skill_suggestions"):
            name = f"annotations/{prefix}{suffix}.jsonl"
            path = root / name
            rows: list[SkillAnnotation | SkillSuggestionSet] = []
            if suffix == "skill_labels":
                rows.extend(label_rows)
            elif path.exists():
                rows.extend(read_jsonl(path, SkillSuggestionSet))
            seen: set[str] = set()
            for row in rows:
                counts[f"{prefix}{suffix}_checked"] += 1
                reasons = []
                vacancy = proposed.get(row.vacancy_key)
                if row.vacancy_key in seen:
                    reasons.append("duplicate_record")
                seen.add(row.vacancy_key)
                if isinstance(row, SkillSuggestionSet) and row.blind_pilot:
                    annotation = labels.get(row.vacancy_key)
                    if annotation is not None and annotation.review_method != "manual":
                        reasons.append("blind_pilot_assistance_conflict")
                if vacancy is None:
                    reasons.append("removed_or_boundary_changed")
                else:
                    if not _eligible(vacancy):
                        reasons.append("no_longer_eligible")
                    if vacancy.partition != partition:
                        reasons.append("partition_mismatch")
                    if row.source_text_hash != vacancy.source_text_hash:
                        reasons.append("source_text_changed")
                    spans = row.mentions if isinstance(row, SkillAnnotation) else row.suggestions
                    previous_end = 0
                    for span in spans:
                        if (
                            vacancy.description_text[span.start_char : span.end_char]
                            != span.surface
                        ):
                            reasons.append("span_mismatch")
                        if span.start_char < previous_end:
                            reasons.append("overlapping_spans")
                        previous_end = span.end_char
                if reasons:
                    issues.append(
                        {
                            "file": name,
                            "vacancy_key": row.vacancy_key,
                            "reasons": sorted(set(reasons)),
                        }
                    )
                else:
                    counts[f"{prefix}{suffix}_valid"] += 1
    return {"counts": dict(counts), "blocking_issues": issues, "blocking_issue_count": len(issues)}


def audit_refresh(data_root: Path) -> dict[str, Any]:
    """Never replace canonical data, labels, candidates or the frozen split."""
    inputs = _inputs(data_root)
    parent = data_root / "processed/dataset_refreshes"
    parent.mkdir(parents=True, exist_ok=True)
    target = Path(tempfile.mkdtemp(prefix="audit-", dir=parent))
    output = target / "canonical_vacancies.jsonl"
    quality = target / "canonical_quality_report.json"
    train_labels = data_root / "annotations/train_alert_labels.jsonl"
    build_canonical_dataset(
        data_root / "staging/job_alert_emails.jsonl",
        data_root / "processed/vacancy_candidates.jsonl",
        data_root / "staging/quarantined_email_alerts.jsonl",
        data_root / "annotations/frozen_alert_split.jsonl",
        data_root / "annotations/alert_labels.jsonl",
        output,
        quality,
        additional_labels_paths=(train_labels,) if train_labels.exists() else (),
    )
    proposed = {row.vacancy_key: row for row in read_jsonl(output, CanonicalVacancy)}
    old_path = data_root / "processed/canonical_vacancies.jsonl"
    old = (
        {row.vacancy_key: row for row in read_jsonl(old_path, CanonicalVacancy)}
        if old_path.exists()
        else {}
    )
    changes: Counter[str] = Counter()
    changed: list[dict[str, Any]] = []
    for key in sorted(old.keys() | proposed.keys()):
        before, after = old.get(key), proposed.get(key)
        reasons = []
        if before is None:
            reasons.append("added")
        elif after is None:
            reasons.append("removed")
        else:
            if before.source_text_hash != after.source_text_hash:
                reasons.append("source_text_changed")
            if _eligible(before) != _eligible(after):
                reasons.append("eligibility_changed")
            if before != after and not reasons:
                reasons.append("metadata_changed")
        for reason in reasons or ["unchanged"]:
            changes[reason] += 1
        if reasons:
            reference = after or before
            assert reference is not None
            changed.append(
                {
                    "vacancy_key": key,
                    "reasons": reasons,
                    "source_message_index": reference.source_message_index,
                    "source_start_line": reference.source_start_line,
                    "source_end_line": reference.source_end_line,
                }
            )
    reconciliation = _reconcile(data_root, proposed)
    if inputs != _inputs(data_root):
        raise ValueError("Refresh inputs changed during the audit; rerun while review is idle")
    report = {
        "schema_version": "dataset-refresh-audit/v1",
        "input_sha256": inputs,
        "output_sha256": {output.name: sha256_file(output), quality.name: sha256_file(quality)},
        "old_record_count": len(old),
        "proposed_record_count": len(proposed),
        "proposed_eligible_counts": dict(
            Counter(row.partition for row in proposed.values() if _eligible(row))
        ),
        "change_counts": dict(changes),
        "changed_records": changed,
        **reconciliation,
        "safe_to_replace_after_review": reconciliation["blocking_issue_count"] == 0,
        "working_dataset_replaced": False,
        "interpretation": "Audit only. Never relocate spans or remove stale labels automatically.",
    }
    write_json(target / "refresh_audit.json", report)
    return {
        "audit_file": str(target / "refresh_audit.json"),
        **{
            key: value
            for key, value in report.items()
            if key not in {"input_sha256", "output_sha256", "changed_records", "blocking_issues"}
        },
    }


def evaluate_boundaries(data_root: Path) -> dict[str, Any]:
    """Compare old/revised predictions on development only, leaving frozen inputs intact."""
    inputs = _inputs(data_root)
    sample = data_root / "annotations/review_sample.jsonl"
    labels = data_root / "annotations/alert_labels.jsonl"
    sample_rows = read_jsonl(sample, SampleItem)
    split_path = data_root / "annotations/frozen_alert_split.jsonl"
    manifest = json.loads(split_path.with_suffix(".jsonl.manifest.json").read_text())
    expected_inputs = {
        "alerts": inputs["staging/job_alert_emails.jsonl"],
        "candidates": inputs["processed/vacancy_candidates.jsonl"],
        "quarantine": inputs["staging/quarantined_email_alerts.jsonl"],
        "development_sample": inputs["annotations/review_sample.jsonl"],
    }
    if (
        manifest.get("schema_version") != "alert-split-manifest/v1"
        or manifest.get("input_sha256") != expected_inputs
        or manifest.get("split_sha256") != sha256_file(split_path)
    ):
        raise ValueError("Frozen inputs changed; boundary evaluation will not proceed")
    assignments = {row.message_key: row for row in read_jsonl(split_path, SplitAssignment)}
    for row in sample_rows:
        assignment = assignments.get(row.message_key)
        if (
            assignment is None
            or assignment.partition != "development"
            or assignment.source_content_hash != row.source_content_hash
        ):
            raise ValueError("Boundary comparison requires source-bound development emails only")
    if any(row.review_method != "manual" for row in read_jsonl(labels, AlertAnnotation)):
        raise ValueError("Boundary comparison requires independent development labels")
    keys = {row.message_key for row in sample_rows}
    alerts = read_jsonl(data_root / "staging/job_alert_emails.jsonl", StagedEmailAlertInput)
    parent = data_root / "processed/boundary_evaluations"
    parent.mkdir(parents=True, exist_ok=True)
    target = Path(tempfile.mkdtemp(prefix="evaluation-", dir=parent))
    predictions = target / "proposed_candidates.jsonl"
    write_jsonl(
        predictions,
        [
            row
            for alert in alerts
            if alert.message_key in keys
            for row in split_alert(alert).candidates
        ],
    )
    report = {
        "schema_version": "boundary-comparison/v1",
        "splitter_version": BOUNDARY_VERSION,
        "splitter_code_sha256": sha256_file(
            Path(__file__).parents[1] / "preprocessing/vacancy_splitter.py"
        ),
        "input_sha256": inputs,
        "baseline": evaluate_sample(
            sample, labels, data_root / "processed/vacancy_candidates.jsonl"
        ),
        "proposed": evaluate_sample(sample, labels, predictions),
        "interpretation": "Development diagnostics only; proposals always require human review.",
    }
    if inputs != _inputs(data_root):
        raise ValueError("Evaluation inputs changed; rerun while review is idle")
    write_json(target / "comparison.json", report)
    return {
        "comparison_file": str(target / "comparison.json"),
        **{key: value for key, value in report.items() if key != "input_sha256"},
    }
