from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from skillgap.annotation.dataset import CanonicalVacancy, SplitAssignment
from skillgap.annotation.io import read_jsonl, write_jsonl
from skillgap.annotation.skill_dataset import SkillDatasetRow, evaluate_skills, export_skill_dataset
from skillgap.annotation.skills import (
    SkillAnnotation,
    SkillMention,
    SkillReviewRepository,
    SkillSuggestionSet,
    SuggestedSkill,
)
from skillgap.ingestion.manifest import sha256_file


def _data(root: Path) -> SkillReviewRepository:
    repo = SkillReviewRepository(root)
    texts = ["🙂 Python and SQL", "No explicit technology. Linux.", "Python"]
    vacancies = [
        CanonicalVacancy(
            vacancy_key=str(index),
            source_message_key=f"email-{index}",
            source_content_hash=f"hash-{index}",
            source_message_index=index,
            source_start_line=1,
            source_end_line=1,
            source_text_hash=hashlib.sha256(text.encode()).hexdigest(),
            partition="development",
            annotated_at="2026-10-09T00:00:00+00:00",
            observed_at="2025-01-01T00:00:00+00:00",
            posting_date=None,
            posting_date_basis="unknown",
            title="Synthetic tech role",
            description_text=text,
            tech_relevance="yes",
            market_scope="kenya",
            market_scope_basis="source_curation",
        )
        for index, text in enumerate(texts, 1)
    ]
    write_jsonl(repo.vacancies_path, vacancies)
    write_jsonl(
        root / "annotations" / "frozen_alert_split.jsonl",
        [
            SplitAssignment(
                message_key=row.source_message_key,
                source_content_hash=row.source_content_hash,
                source_message_index=row.source_message_index,
                source_year="2025",
                partition=row.partition,
            )
            for row in vacancies
        ],
    )
    python = SkillMention(
        start_char=2, end_char=8, surface="Python", skill_id="skill:python", requirement="required"
    )
    sql = SkillMention(
        start_char=13, end_char=16, surface="SQL", unmapped_label="SQL", requirement="mentioned"
    )
    gold = [[python, sql], [], [python.model_copy(update={"start_char": 0, "end_char": 6})]]
    labels = [
        SkillAnnotation(
            vacancy_key=row.vacancy_key,
            source_text_hash=row.source_text_hash,
            annotated_at="2026-10-09T00:00:00+00:00",
            decision="annotated" if mentions else "no_explicit_skills",
            mentions=mentions,
            review_method="assisted" if row.vacancy_key == "3" else "manual",
            suggestion_run_id="test-run" if row.vacancy_key == "3" else None,
        )
        for row, mentions in zip(vacancies, gold, strict=True)
    ]
    write_jsonl(repo.labels_path, labels)
    spans = [
        [
            SuggestedSkill(**python.model_dump(), model_score=0.8, entity_label="language"),
            SuggestedSkill(
                start_char=9,
                end_char=12,
                surface="and",
                unmapped_label="and",
                requirement="unclear",
                model_score=0.5,
                entity_label="skill",
            ),
        ],
        [
            SuggestedSkill(
                start_char=0,
                end_char=2,
                surface="No",
                unmapped_label="No",
                requirement="unclear",
                model_score=0.7,
                entity_label="skill",
            )
        ],
        [
            SuggestedSkill(
                start_char=0,
                end_char=6,
                surface="Python",
                skill_id="skill:sql",
                requirement="unclear",
                model_score=0.8,
                entity_label="language",
            )
        ],
    ]
    write_jsonl(
        repo.suggestions_path,
        [
            SkillSuggestionSet(
                vacancy_key=row.vacancy_key,
                source_text_hash=row.source_text_hash,
                run_id="test-run",
                model_id="synthetic-model",
                model_revision="test-sha",
                generated_at="2026-10-09",
                threshold=0.4,
                blind_pilot=row.vacancy_key == "1",
                suggestions=predictions,
            )
            for row, predictions in zip(vacancies, spans, strict=True)
        ],
    )
    return repo


def test_strict_metrics_separate_pilot_and_assisted_and_include_negative_roles(
    tmp_path: Path,
) -> None:
    _data(tmp_path)
    result = evaluate_skills(tmp_path, tmp_path / "evaluation.json", tmp_path / "curation.json")
    pilot = result["cohorts"]["blind_pilot_manual"]
    assert pilot["roles"] == 1
    assert pilot["span_precision"] == pilot["span_recall"] == pilot["span_f1"] == 0.5
    assert pilot["normalization_accuracy_on_exact_matched_mapped_gold"] == 1
    negative = result["cohorts"]["other_manual"]
    assert negative["false_positive_spans"] == 1
    assert negative["span_recall"] is None
    assisted = result["cohorts"]["assisted_agreement"]
    assert assisted["span_f1"] == 1
    assert assisted["normalization_accuracy_on_exact_matched_mapped_gold"] == 0
    assert result["annotation_audit"]["unmapped_mentions"] == 1
    assert result["annotation_audit"]["vocabulary_coverage_review"][0]["title"] == (
        "Synthetic tech role"
    )
    import json

    queue = json.loads((tmp_path / "curation.json").read_text())
    assert queue["terms"][0]["existing_alias_id"] == "skill:sql"


def test_export_is_immutable_preserves_sources_and_partitions_and_does_not_modify_labels(
    tmp_path: Path,
) -> None:
    repo = _data(tmp_path)
    before = sha256_file(repo.labels_path)
    result = export_skill_dataset(tmp_path, tmp_path / "snapshots")
    target = Path(result["snapshot_directory"])
    assert result["counts"] == {"independent": 2, "assisted": 1}
    assert result["ready_for_model_training"] is False
    assert result["suggestion_provenance"]["current_runs"][0]["model_revision"] == "test-sha"
    rows = read_jsonl(target / "independent.jsonl", SkillDatasetRow)
    assert all(row.vacancy.partition == "development" for row in rows)
    assert rows[0].vacancy.observed_at == "2025-01-01T00:00:00+00:00"
    assert rows[0].vacancy.posting_date is None
    assert rows[0].annotation.mentions[0].start_char == 2
    assert sha256_file(repo.labels_path) == before
    assert export_skill_dataset(tmp_path, tmp_path / "snapshots")["reused_existing_snapshot"]
    write_jsonl(target / "independent.jsonl", [])
    with pytest.raises(ValueError, match="changed"):
        export_skill_dataset(tmp_path, tmp_path / "snapshots")


def test_export_rejects_incomplete_labels_and_changed_frozen_partition(tmp_path: Path) -> None:
    repo = _data(tmp_path)
    labels = read_jsonl(repo.labels_path, SkillAnnotation)
    write_jsonl(repo.labels_path, labels[:-1])
    with pytest.raises(ValueError, match="pending and deferred"):
        export_skill_dataset(tmp_path, tmp_path / "snapshots")
    assert not (tmp_path / "snapshots").exists()
    write_jsonl(repo.labels_path, labels)
    path = tmp_path / "annotations" / "frozen_alert_split.jsonl"
    assignments = read_jsonl(path, SplitAssignment)
    assignments[0].partition = "holdout"
    write_jsonl(path, assignments)
    with pytest.raises(ValueError, match="frozen source partition"):
        export_skill_dataset(tmp_path, tmp_path / "snapshots")


def test_evaluation_rejects_stale_suggestions_and_source_overwrite(tmp_path: Path) -> None:
    repo = _data(tmp_path)
    with pytest.raises(ValueError, match="source files"):
        evaluate_skills(tmp_path, repo.labels_path, tmp_path / "curation.json")
    proposals = read_jsonl(repo.suggestions_path, SkillSuggestionSet)
    proposals[0].source_text_hash = "changed"
    write_jsonl(repo.suggestions_path, proposals)
    with pytest.raises(ValueError, match="changed or ineligible"):
        evaluate_skills(tmp_path, tmp_path / "evaluation.json", tmp_path / "curation.json")


def test_alias_mapping_flags_and_whitespace_are_not_silently_corrected(tmp_path: Path) -> None:
    repo = _data(tmp_path)
    labels = read_jsonl(repo.labels_path, SkillAnnotation)
    labels[0].mentions[0].skill_id = "skill:sql"
    labels[0].mentions[1].start_char = 12
    labels[0].mentions[1].surface = " SQL"
    write_jsonl(repo.labels_path, labels)
    before = sha256_file(repo.labels_path)
    report = evaluate_skills(tmp_path, tmp_path / "evaluation.json", tmp_path / "curation.json")
    flags = report["annotation_audit"]["alias_mapping_review"]
    assert flags[0]["current_skill_id"] == "skill:sql"
    assert flags[0]["candidate_skill_id"] == "skill:python"
    assert report["annotation_audit"]["boundary_whitespace_review"][0]["start_char"] == 12
    assert sha256_file(repo.labels_path) == before
