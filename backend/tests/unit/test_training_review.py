"""Synthetic partition, provenance and non-destructive training review tests."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from skillgap.annotation.dataset import (
    CanonicalVacancy,
    SplitAssignment,
    build_canonical_dataset,
    freeze_split,
)
from skillgap.annotation.io import read_jsonl, write_jsonl
from skillgap.annotation.models import AlertAnnotation, SampleItem, VacancyLabel
from skillgap.annotation.repository import ReviewRepository
from skillgap.annotation.skill_dataset import evaluate_skills, export_skill_dataset
from skillgap.annotation.skills import SkillAnnotation, SkillMention, SkillReviewRepository
from skillgap.annotation.suggestions import generate_suggestions
from skillgap.annotation.training import checked_training_sample, create_training_sample
from skillgap.core.config import settings
from skillgap.ingestion.manifest import sha256_file
from skillgap.preprocessing.models import StagedEmailAlertInput
from skillgap.preprocessing.vacancy_splitter import split_alert


def _prepare(root: Path) -> dict[str, Path]:
    paths = {
        "alerts": root / "staging/job_alert_emails.jsonl",
        "candidates": root / "processed/vacancy_candidates.jsonl",
        "quarantine": root / "staging/quarantined_email_alerts.jsonl",
        "sample": root / "annotations/review_sample.jsonl",
        "split": root / "annotations/frozen_alert_split.jsonl",
        "labels": root / "annotations/alert_labels.jsonl",
        "output": root / "processed/canonical_vacancies.jsonl",
        "report": root / "processed/canonical_quality_report.json",
    }
    alerts = [
        StagedEmailAlertInput(
            schema_version="email-alert/v1",
            message_key=f"{index:064x}",
            sent_at=f"202{index % 3 + 3}-01-01T00:00:00+00:00",
            subject="Synthetic alert",
            sender_domain="example.org",
            text=f"Role: Engineer {index}\nUse SPSS and Python for task {index}.",
            content_hash=hashlib.sha256(f"email-{index}".encode()).hexdigest(),
            source_message_index=index,
            links=[],
            truncated=False,
            warnings=[],
        )
        for index in range(1, 13)
    ]
    write_jsonl(paths["alerts"], alerts)
    write_jsonl(
        paths["candidates"], [row for alert in alerts for row in split_alert(alert).candidates]
    )
    write_jsonl(paths["quarantine"], [])
    write_jsonl(
        paths["sample"],
        [
            SampleItem(
                message_key=alerts[0].message_key,
                source_content_hash=alerts[0].content_hash,
                source_message_index=1,
                source_year="2024",
                stratum="explicit_single",
                predicted_count=1,
            )
        ],
    )
    freeze_split(
        paths["alerts"],
        paths["candidates"],
        paths["quarantine"],
        paths["sample"],
        paths["split"],
        holdout_target=2,
    )
    write_jsonl(paths["labels"], [])
    return paths


def _build(paths: dict[str, Path], extra: Path | None = None) -> None:
    build_canonical_dataset(
        paths["alerts"],
        paths["candidates"],
        paths["quarantine"],
        paths["split"],
        paths["labels"],
        paths["output"],
        paths["report"],
        additional_labels_paths=(extra,) if extra else (),
    )


def test_training_batch_extends_without_changing_labels_or_holdout(tmp_path: Path) -> None:
    paths = _prepare(tmp_path)
    split_hash = sha256_file(paths["split"])
    create_training_sample(tmp_path, target=2)
    first = checked_training_sample(tmp_path)
    repository = ReviewRepository(tmp_path, "train_pool")
    repository.save(first[0].message_key, "not_job", [])
    labels_hash = sha256_file(repository.labels_path)
    assert create_training_sample(tmp_path, target=2)["reused"] is True
    create_training_sample(tmp_path, target=4)
    assert checked_training_sample(tmp_path)[:2] == first
    assert sha256_file(repository.labels_path) == labels_hash
    assert sha256_file(paths["split"]) == split_hash
    assignments = {row.message_key: row for row in read_jsonl(paths["split"], SplitAssignment)}
    assert all(
        assignments[row.message_key].partition == "train_pool"
        for row in checked_training_sample(tmp_path)
    )
    with pytest.raises(ValueError, match="shrink"):
        create_training_sample(tmp_path, target=1)
    write_jsonl(repository.sample_path, read_jsonl(paths["sample"], SampleItem))
    with pytest.raises(ValueError, match="checksum"):
        checked_training_sample(tmp_path)


def test_queue_api_isolates_saves_and_rejects_holdout(
    tmp_path: Path, client: TestClient, monkeypatch
) -> None:
    paths = _prepare(tmp_path)
    create_training_sample(tmp_path, target=2)
    monkeypatch.setattr(settings, "annotation_data_root", tmp_path)
    monkeypatch.setattr(settings, "annotation_review_enabled", True)
    monkeypatch.setattr(settings, "environment", "development")
    api = "/api/v1/annotations"
    assert client.get(f"{api}/status?queue=holdout").status_code == 422
    next_item = client.get(f"{api}/next?stratum=all&queue=train_pool").json()
    key = next_item["message_key"]
    dev_hash = sha256_file(paths["labels"])
    body = {
        "decision": "job_alert",
        "vacancies": [
            {
                "start_line": 1,
                "end_line": 2,
                "title": "Engineer",
                "tech_relevance": "yes",
                "market_scope": "kenya",
                "market_scope_basis": "source_curation",
            }
        ],
    }
    assert client.put(f"{api}/items/{key}/label?queue=train_pool", json=body).status_code == 200
    assert sha256_file(paths["labels"]) == dev_hash
    assert client.get(f"{api}/items/{key}").status_code == 404
    dev_key = read_jsonl(paths["sample"], SampleItem)[0].message_key
    assert client.get(f"{api}/items/{dev_key}?queue=train_pool").status_code == 404
    _build(paths, tmp_path / "annotations/train_alert_labels.jsonl")
    vacancy = read_jsonl(paths["output"], CanonicalVacancy)[0]
    skills = "/api/v1/skill-annotations"
    assert client.get(f"{skills}/status").json()["total"] == 0
    assert client.get(f"{skills}/status?queue=train_pool").json()["total"] == 1
    assert client.get(f"{skills}/items/{vacancy.vacancy_key}").status_code == 404
    start = vacancy.description_text.index("SPSS")
    skill_body = {
        "decision": "annotated",
        "mentions": [
            {
                "start_char": start,
                "end_char": start + 4,
                "surface": "SPSS",
                "unmapped_label": "SPSS",
                "requirement": "required",
            }
        ],
    }
    assert (
        client.put(
            f"{skills}/items/{vacancy.vacancy_key}/label?queue=train_pool", json=skill_body
        ).status_code
        == 200
    )
    assert not (tmp_path / "annotations/skill_labels.jsonl").exists()
    train_labels = tmp_path / "annotations/train_skill_labels.jsonl"
    before = sha256_file(train_labels)
    queue = client.get(f"{skills}/curation?queue=train_pool").json()
    assert queue["terms"][0]["existing_alias_name"] == "SPSS"
    assert sha256_file(train_labels) == before
    report = evaluate_skills(tmp_path, tmp_path / "evaluation.json", tmp_path / "curation.json")
    assert report["annotation_audit"]["partitions"] == {"train_pool": 1}
    snapshot = export_skill_dataset(tmp_path, tmp_path / "processed/skill_datasets")
    assert snapshot["annotation_audit"]["partitions"] == {"train_pool": 1}
    assert snapshot["ready_for_model_training"] is False


def test_additional_labels_reject_wrong_partition_and_duplicates(tmp_path: Path) -> None:
    paths = _prepare(tmp_path)
    alerts = read_jsonl(paths["alerts"], StagedEmailAlertInput)
    extra = tmp_path / "annotations/train_alert_labels.jsonl"
    label = AlertAnnotation(
        message_key=alerts[0].message_key,
        source_content_hash=alerts[0].content_hash,
        annotated_at="2026-10-11",
        decision="not_job",
        vacancies=[],
    )
    write_jsonl(extra, [label])
    with pytest.raises(ValueError, match="training pool"):
        _build(paths, extra)
    write_jsonl(paths["labels"], [label])
    with pytest.raises(ValueError, match="Duplicate label"):
        _build(paths, extra)


def test_v3_vocabulary_keeps_legacy_labels_and_partitioned_suggestions(tmp_path: Path) -> None:
    paths = _prepare(tmp_path)
    create_training_sample(tmp_path, target=1)
    repository = ReviewRepository(tmp_path, "train_pool")
    item = checked_training_sample(tmp_path)[0]
    repository.save(
        item.message_key,
        "job_alert",
        [
            VacancyLabel(
                start_line=1,
                end_line=2,
                title="Engineer",
                tech_relevance="yes",
                market_scope="kenya",
                market_scope_basis="source_curation",
            )
        ],
    )
    _build(paths, repository.labels_path)
    row = read_jsonl(paths["output"], CanonicalVacancy)[0]
    start = row.description_text.index("SPSS")
    annotation = SkillAnnotation(
        taxonomy_version="local-skills/v2",
        vacancy_key=row.vacancy_key,
        source_text_hash=row.source_text_hash,
        annotated_at="2026-10-11",
        decision="annotated",
        mentions=[
            SkillMention(
                start_char=start,
                end_char=start + 4,
                surface="SPSS",
                unmapped_label="SPSS",
                requirement="required",
            )
        ],
    )
    skills = SkillReviewRepository(tmp_path, "train_pool")
    write_jsonl(skills.labels_path, [annotation])
    assert skills._checked()[1][row.vacancy_key].taxonomy_version == "local-skills/v2"
    result = generate_suggestions(
        paths["output"],
        skills.suggestions_path,
        partition="train_pool",
        predictor=lambda _text: [],
        model_revision="synthetic-test-revision",
    )
    assert result["roles"] == 1
    with pytest.raises(ValueError, match="No verified"):
        generate_suggestions(
            paths["output"],
            tmp_path / "dev-proposals.jsonl",
            partition="development",
            predictor=lambda _text: [],
            model_revision="synthetic-test-revision",
        )
