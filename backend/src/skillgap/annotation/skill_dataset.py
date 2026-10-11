"""Audit reviewed skill spans, evaluate assistance, and freeze private snapshots."""

from __future__ import annotations

import hashlib
import json
import re
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from skillgap.annotation.dataset import CanonicalVacancy, SplitAssignment
from skillgap.annotation.io import read_jsonl, write_json, write_jsonl
from skillgap.annotation.skills import (
    SkillAnnotation,
    SkillReviewRepository,
    SkillSuggestionSet,
)
from skillgap.annotation.suggestions import ALIASES, vocabulary_spans
from skillgap.annotation.taxonomy import TAXONOMY_VERSION, VOCABULARY
from skillgap.ingestion.manifest import sha256_file, utc_now


class SkillDatasetRow(BaseModel):
    """Preserve exact text, human judgement, and original partition together."""

    model_config = ConfigDict(extra="forbid", strict=True)
    schema_version: Literal["skill-dataset-row/v1"] = "skill-dataset-row/v1"
    scope: Literal["technical_skills"] = "technical_skills"
    review_group: Literal["independent", "assisted"]
    vacancy: CanonicalVacancy
    annotation: SkillAnnotation


def _normalise(value: str) -> str:
    return re.sub(r"\s+", " ", value.strip()).casefold()


def _load(
    data_root: Path,
) -> tuple[
    SkillReviewRepository,
    dict[str, CanonicalVacancy],
    dict[str, SkillAnnotation],
    dict[str, SkillSuggestionSet],
    dict[str, str | None],
]:
    repo = SkillReviewRepository(data_root)
    input_hashes = _inputs(repo, data_root)
    vacancies, labels = repo._checked()
    split_path = data_root / "annotations" / "frozen_alert_split.jsonl"
    split_rows = read_jsonl(split_path, SplitAssignment)
    assignments = {row.message_key: row for row in split_rows}
    if len(assignments) != len(split_rows):
        raise ValueError("Frozen split has duplicate source keys")
    for vacancy in vacancies.values():
        assignment = assignments.get(vacancy.source_message_key)
        if assignment is None or (
            assignment.partition != vacancy.partition
            or assignment.source_content_hash != vacancy.source_content_hash
        ):
            raise ValueError("Canonical vacancy does not match its frozen source partition")
    rows = repo._proposals()
    proposals = {row.vacancy_key: row for row in rows}
    if len(proposals) != len(rows):
        raise ValueError("Suggestions contain duplicate vacancy keys")
    for key, proposal in proposals.items():
        proposed_vacancy = vacancies.get(key)
        if (
            proposed_vacancy is None
            or proposal.source_text_hash != proposed_vacancy.source_text_hash
        ):
            raise ValueError("Suggestions refer to changed or ineligible canonical text")
        previous_end = 0
        for mention in proposal.suggestions:
            if (
                proposed_vacancy.description_text[mention.start_char : mention.end_char]
                != mention.surface
                or mention.start_char < previous_end
            ):
                raise ValueError("Suggestion spans are invalid or overlapping")
            previous_end = mention.end_char
        if proposal.blind_pilot and key in labels and labels[key].review_method != "manual":
            raise ValueError("Blind pilot cannot contain model-assisted labels")
    if _inputs(repo, data_root) != input_hashes:
        raise ValueError("Sources changed while reading; retry the audit or export")
    return repo, vacancies, labels, proposals, input_hashes


def _metrics(
    keys: list[str], labels: dict[str, SkillAnnotation], proposals: dict[str, SkillSuggestionSet]
) -> dict[str, Any]:
    predicted = gold = matched = normalized_support = normalized_correct = 0
    errors: list[dict[str, object]] = []
    for key in keys:
        gold_spans = {(row.start_char, row.end_char): row for row in labels[key].mentions}
        predicted_spans = {
            (row.start_char, row.end_char): row for row in proposals[key].suggestions
        }
        common = gold_spans.keys() & predicted_spans.keys()
        predicted += len(predicted_spans)
        gold += len(gold_spans)
        matched += len(common)
        for span in common:
            expected = gold_spans[span].skill_id
            if expected is not None:
                normalized_support += 1
                normalized_correct += predicted_spans[span].skill_id == expected
        false_positives = sorted(predicted_spans.keys() - gold_spans.keys())
        false_negatives = sorted(gold_spans.keys() - predicted_spans.keys())
        wrong_mapping = sorted(
            span
            for span in common
            if gold_spans[span].skill_id is not None
            and predicted_spans[span].skill_id != gold_spans[span].skill_id
        )
        if false_positives or false_negatives or wrong_mapping:
            # No vacancy text or personal details are copied into the aggregate report.
            errors.append(
                {
                    "vacancy_key": key,
                    "extra_span_offsets": false_positives,
                    "missed_span_offsets": false_negatives,
                    "incorrect_mapping_offsets": wrong_mapping,
                }
            )
    return {
        "roles": len(keys),
        "predicted_spans": predicted,
        "human_spans": gold,
        "exact_span_matches": matched,
        "false_positive_spans": predicted - matched,
        "false_negative_spans": gold - matched,
        "span_precision": matched / predicted if predicted else None,
        "span_recall": matched / gold if gold else None,
        "span_f1": 2 * matched / (predicted + gold) if predicted + gold else None,
        "normalization_accuracy_on_exact_matched_mapped_gold": (
            normalized_correct / normalized_support if normalized_support else None
        ),
        "normalization_support": normalized_support,
        "errors": errors,
    }


def _audit(
    vacancies: dict[str, CanonicalVacancy], labels: dict[str, SkillAnnotation]
) -> tuple[dict[str, Any], dict[str, Any]]:
    complete = {key: row for key, row in labels.items() if row.decision != "deferred"}
    mapped: Counter[str] = Counter()
    requirement: Counter[str] = Counter()
    queue: dict[str, dict[str, Any]] = {}
    whitespace_spans: list[dict[str, object]] = []
    alias_mapping_review: list[dict[str, object]] = []
    vocabulary_coverage_review: list[dict[str, object]] = []
    for key, label in complete.items():
        uncovered: list[tuple[int, int]] = []
        for candidate in sorted(
            vocabulary_spans(vacancies[key].description_text),
            key=lambda span: -(span.end_char - span.start_char),
        ):
            if any(
                candidate.start_char < end and start < candidate.end_char
                for start, end in uncovered
            ):
                continue
            if not any(
                candidate.start_char < mention.end_char and mention.start_char < candidate.end_char
                for mention in label.mentions
            ):
                uncovered.append((candidate.start_char, candidate.end_char))
        if uncovered:
            vocabulary_coverage_review.append(
                {
                    "vacancy_key": key,
                    "source_message_index": vacancies[key].source_message_index,
                    "title": vacancies[key].title,
                    "labelled_mentions": len(label.mentions),
                    "unlabelled_vocabulary_occurrences": len(uncovered),
                    "interpretation": "Possible omissions; reread source. Not confirmed errors.",
                }
            )
        for mention in label.mentions:
            requirement[mention.requirement] += 1
            surface = mention.surface.strip()
            alias_id = ALIASES.get(_normalise(surface))
            if alias_id is None and re.fullmatch(r"[A-Z]{2,8}s", surface):
                alias_id = ALIASES.get(_normalise(surface[:-1]))
            if mention.skill_id is not None and alias_id and alias_id != mention.skill_id:
                alias_mapping_review.append(
                    {
                        "vacancy_key": key,
                        "surface": surface,
                        "start_char": mention.start_char,
                        "end_char": mention.end_char,
                        "current_skill_id": mention.skill_id,
                        "candidate_skill_id": alias_id,
                    }
                )
            if mention.surface != mention.surface.strip():
                whitespace_spans.append(
                    {
                        "vacancy_key": key,
                        "start_char": mention.start_char,
                        "end_char": mention.end_char,
                    }
                )
            if mention.skill_id is not None:
                mapped[mention.skill_id] += 1
                continue
            normalized = _normalise(mention.unmapped_label or mention.surface)
            entry = queue.setdefault(
                normalized,
                {
                    "term": mention.unmapped_label,
                    "mentions": 0,
                    "existing_alias_id": ALIASES.get(normalized),
                    "occurrences": [],
                },
            )
            entry["mentions"] += 1
            entry["occurrences"].append(
                {
                    "vacancy_key": key,
                    "start_char": mention.start_char,
                    "end_char": mention.end_char,
                    "surface": mention.surface,
                }
            )
    unmapped = sum(entry["mentions"] for entry in queue.values())
    audit = {
        "eligible_roles": len(vacancies),
        "completed_roles": len(complete),
        "pending_roles": len(vacancies) - len(labels),
        "deferred_roles": len(labels) - len(complete),
        "decisions": dict(Counter(row.decision for row in labels.values())),
        "review_methods": dict(Counter(row.review_method for row in complete.values())),
        "partitions": dict(Counter(vacancies[key].partition for key in complete)),
        "skill_mentions": sum(len(row.mentions) for row in complete.values()),
        "mapped_mentions": sum(mapped.values()),
        "unique_mapped_skills": len(mapped),
        "mapped_skill_mention_counts": dict(sorted(mapped.items())),
        "unmapped_mentions": unmapped,
        "unique_unmapped_terms": len(queue),
        "requirement_labels": dict(requirement),
        "boundary_whitespace_review": whitespace_spans,
        "alias_mapping_review": alias_mapping_review,
        "vocabulary_coverage_review": vocabulary_coverage_review,
        "annotation_complete": bool(vacancies) and len(complete) == len(vacancies),
        "scope": "Explicit technical skills and development methods; soft skills excluded.",
        "scope_requires_human_check": True,
    }
    curation = {
        "schema_version": "skill-curation-queue/v1",
        "taxonomy_version": TAXONOMY_VERSION,
        "terms": sorted(queue.values(), key=lambda row: (-row["mentions"], row["term"] or "")),
        "instructions": [
            "Decide whether each phrase is an in-scope technical competency or method.",
            "Map existing aliases first; add new vocabulary IDs only for distinct concepts.",
            "Revise source labels through the dashboard; this queue never edits human labels.",
            "Check compound phrases and span boundaries; do not infer absent skills.",
        ],
    }
    return audit, curation


def _inputs(repo: SkillReviewRepository, data_root: Path) -> dict[str, str | None]:
    return {
        "canonical_vacancies": sha256_file(repo.vacancies_path),
        "skill_labels": sha256_file(repo.labels_path) if repo.labels_path.exists() else None,
        "train_skill_labels": sha256_file(data_root / "annotations" / "train_skill_labels.jsonl")
        if (data_root / "annotations" / "train_skill_labels.jsonl").exists()
        else None,
        "train_suggestions": sha256_file(
            data_root / "annotations" / "train_skill_suggestions.jsonl"
        )
        if (data_root / "annotations" / "train_skill_suggestions.jsonl").exists()
        else None,
        "suggestions": sha256_file(repo.suggestions_path)
        if repo.suggestions_path.exists()
        else None,
        "frozen_split": sha256_file(data_root / "annotations" / "frozen_alert_split.jsonl"),
        "taxonomy": hashlib.sha256(VOCABULARY.model_dump_json().encode()).hexdigest(),
    }


def evaluate_skills(data_root: Path, output_path: Path, curation_path: Path) -> dict[str, Any]:
    """Strict span metrics; assisted agreement is never independent accuracy."""
    repo, vacancies, labels, proposals, input_hashes = _load(data_root)
    protected = {
        *(path.resolve() for path in [*repo.label_paths, *repo.suggestion_paths]),
        repo.vacancies_path.resolve(),
        repo.labels_path.resolve(),
        repo.suggestions_path.resolve(),
        Path(__file__).with_name("skill_taxonomy.json").resolve(),
        (data_root / "annotations" / "frozen_alert_split.jsonl").resolve(),
    }
    if output_path.resolve() == curation_path.resolve() or (
        {output_path.resolve(), curation_path.resolve()} & protected
    ):
        raise ValueError("Report outputs must differ from each other and all source files")
    complete = {key: row for key, row in labels.items() if row.decision != "deferred"}
    groups: dict[str, list[str]] = {
        "blind_pilot_manual": [],
        "other_manual": [],
        "assisted_agreement": [],
    }
    for key, label in sorted(complete.items()):
        proposal = proposals.get(key)
        if proposal is None:
            continue
        group = (
            "assisted_agreement"
            if label.review_method == "assisted"
            else "blind_pilot_manual"
            if proposal.blind_pilot
            else "other_manual"
        )
        groups[group].append(key)
    audit, curation = _audit(vacancies, labels)
    result: dict[str, Any] = {
        "schema_version": "skill-evaluation/v1",
        "evaluated_at": utc_now().isoformat(),
        "input_sha256": input_hashes,
        "annotation_audit": audit,
        "proposal_system": "GLiNER plus vocabulary matches and overlap resolution",
        "proposal_runs": sorted({row.run_id for row in proposals.values()}),
        "model_checkpoints": sorted(
            {f"{row.model_id}@{row.model_revision}" for row in proposals.values()}
        ),
        "cohorts": {name: _metrics(keys, labels, proposals) for name, keys in groups.items()},
        "partition_cohorts": {
            partition: {
                name: _metrics(
                    [key for key in keys if vacancies[key].partition == partition],
                    labels,
                    proposals,
                )
                for name, keys in groups.items()
            }
            for partition in ("development", "train_pool")
        },
        "completed_roles_without_proposals": sorted(complete.keys() - proposals.keys()),
        "assisted_labels_with_different_current_run": sorted(
            key
            for key in complete
            if complete[key].review_method == "assisted"
            and (key not in proposals or complete[key].suggestion_run_id != proposals[key].run_id)
        ),
        "blind_pilot_total": sum(row.blind_pilot for row in proposals.values()),
        "limitations": [
            "Exact, half-open Unicode-codepoint boundaries are required; no fuzzy span credit.",
            "These evaluate the hybrid proposal system, not isolated raw GLiNER predictions.",
            "Assisted labels measure agreement and cannot establish independent model accuracy.",
            "Manual pilots are small partition-specific diagnostics, not held-out benchmarks.",
            "Human labels have not been independently adjudicated; "
            "review flags make metrics provisional.",
            "Unmapped terms remain visible; normalization accuracy uses mapped gold only.",
            "Requirement classification is not evaluated: proposals deliberately leave it unclear.",
        ],
    }
    curation["input_sha256"] = result["input_sha256"]
    write_json(output_path, result)
    write_json(curation_path, curation)
    return result


def export_skill_dataset(data_root: Path, output_root: Path) -> dict[str, Any]:
    """Content-addressed snapshot; never resplit development or overwrite labels."""
    repo, vacancies, labels, proposals, inputs = _load(data_root)
    audit, curation = _audit(vacancies, labels)
    if not audit["annotation_complete"]:
        raise ValueError("Complete pending and deferred eligible skill labels before export")
    version = "v1-" + hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()[:16]
    target = output_root / version
    if target.exists():
        existing_manifest = json.loads((target / "manifest.json").read_text(encoding="utf-8"))
        if existing_manifest.get("input_sha256") != inputs:
            raise ValueError("Existing snapshot has different inputs")
        for filename in ("independent.jsonl", "assisted.jsonl", "taxonomy.json", "curation.json"):
            if sha256_file(target / filename) != existing_manifest["output_sha256"][filename]:
                raise ValueError("Existing snapshot is incomplete or has been changed")
        return {
            "snapshot_directory": str(target),
            "reused_existing_snapshot": True,
            **existing_manifest,
        }
    if output_root.resolve() in {
        *(path.resolve() for path in [*repo.label_paths, *repo.suggestion_paths]),
        repo.vacancies_path.resolve(),
        repo.labels_path.resolve(),
        repo.suggestions_path.resolve(),
    }:
        raise ValueError("Snapshot directory must differ from source files")
    output_root.mkdir(parents=True, exist_ok=True)
    # Build outside the final version path; interrupted writes cannot publish a snapshot.
    with tempfile.TemporaryDirectory(prefix=f".{version}-", dir=output_root) as directory:
        metadata_by_run = {
            row.run_id: {
                "run_id": row.run_id,
                "model_id": row.model_id,
                "model_revision": row.model_revision,
                "threshold": row.threshold,
                "taxonomy_version": row.taxonomy_version,
            }
            for row in proposals.values()
        }
        proposal_metadata = {
            "current_runs": [metadata_by_run[key] for key in sorted(metadata_by_run)],
            "assisted_label_run_ids": sorted(
                {
                    label.suggestion_run_id
                    for label in labels.values()
                    if label.suggestion_run_id is not None
                }
            ),
        }
        manifest = _write_snapshot(
            Path(directory), version, inputs, audit, curation, vacancies, labels, proposal_metadata
        )
        Path(directory).rename(target)
    return {"snapshot_directory": str(target), "reused_existing_snapshot": False, **manifest}


def _write_snapshot(
    target: Path,
    version: str,
    inputs: dict[str, str | None],
    audit: dict[str, Any],
    curation: dict[str, Any],
    vacancies: dict[str, CanonicalVacancy],
    labels: dict[str, SkillAnnotation],
    proposal_metadata: dict[str, Any],
) -> dict[str, Any]:
    independent: list[SkillDatasetRow] = []
    assisted: list[SkillDatasetRow] = []
    for key, label in sorted(labels.items()):
        group: Literal["independent", "assisted"] = (
            "independent" if label.review_method == "manual" else "assisted"
        )
        row = SkillDatasetRow(review_group=group, vacancy=vacancies[key], annotation=label)
        (independent if group == "independent" else assisted).append(row)
    write_jsonl(target / "independent.jsonl", independent)
    write_jsonl(target / "assisted.jsonl", assisted)
    write_json(target / "taxonomy.json", VOCABULARY.model_dump(mode="json"))
    write_json(target / "curation.json", curation)
    manifest: dict[str, Any] = {
        "schema_version": "skill-dataset-manifest/v1",
        "dataset_version": version,
        "created_at": utc_now().isoformat(),
        "taxonomy_version": TAXONOMY_VERSION,
        "input_sha256": inputs,
        "suggestion_provenance": proposal_metadata,
        "output_sha256": {
            name: sha256_file(target / name)
            for name in ("independent.jsonl", "assisted.jsonl", "taxonomy.json", "curation.json")
        },
        "counts": {"independent": len(independent), "assisted": len(assisted)},
        "annotation_audit": audit,
        "ready_for_model_training": False,
        "ready_for_final_evaluation": False,
        "limitations": [
            "This is an annotation snapshot, not a claim of training readiness or final accuracy.",
            "Original alert-level partitions are preserved; never randomly resplit these rows.",
            "Resolve vocabulary and scope questions before treating labels as an adjudicated set.",
            "Collect reviewed train-pool roles for fitting; keep frozen holdout independent.",
            "Observed email timestamps are not verified original posting dates.",
        ],
    }
    write_json(target / "manifest.json", manifest)
    return manifest
