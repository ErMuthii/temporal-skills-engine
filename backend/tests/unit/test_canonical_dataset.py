from __future__ import annotations

from pathlib import Path

import pytest

from skillgap.annotation.dataset import (
    CanonicalVacancy,
    SplitAssignment,
    build_canonical_dataset,
    freeze_split,
)
from skillgap.annotation.io import read_jsonl, write_jsonl
from skillgap.annotation.models import AlertAnnotation, SampleItem, VacancyLabel
from skillgap.preprocessing.models import StagedEmailAlertInput
from skillgap.preprocessing.vacancy_splitter import split_alert


def _alert(index: int, text: str) -> StagedEmailAlertInput:
    return StagedEmailAlertInput(
        schema_version="email-alert/v1",
        message_key=f"{index:064x}",
        sent_at=f"202{index % 3 + 3}-03-01T12:00:00+00:00",
        subject="Synthetic career alert",
        sender_domain="example.org",
        text=text,
        links=[],
        content_hash=f"{100 + index:064x}",
        source_message_index=index,
        truncated=False,
        warnings=[],
    )


def _inputs(tmp_path: Path) -> tuple[Path, Path, Path, Path, list[StagedEmailAlertInput]]:
    alerts = [
        _alert(1, "Role: Backend Developer\nBuild Python APIs."),
        _alert(2, "Role: Backend Developer\nBuild Python APIs."),
        _alert(3, "Role: Data Analyst\nUse SQL."),
        _alert(4, "Role: IT Support\nMaintain devices."),
        _alert(5, "Role: Cloud Engineer\nOperate systems."),
        _alert(6, "A careers event, not a vacancy."),
    ]
    alerts_path = tmp_path / "alerts.jsonl"
    candidates_path = tmp_path / "candidates.jsonl"
    quarantine_path = tmp_path / "quarantine.jsonl"
    sample_path = tmp_path / "sample.jsonl"
    write_jsonl(alerts_path, alerts)
    write_jsonl(
        candidates_path,
        [candidate for alert in alerts for candidate in split_alert(alert).candidates],
    )
    write_jsonl(quarantine_path, [])
    write_jsonl(
        sample_path,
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
    return alerts_path, candidates_path, quarantine_path, sample_path, alerts


def _label(alert: StagedEmailAlertInput, *, decision: str = "job_alert") -> AlertAnnotation:
    return AlertAnnotation.model_validate(
        {
            "message_key": alert.message_key,
            "source_content_hash": alert.content_hash,
            "annotated_at": "2026-10-01T12:00:00+00:00",
            "decision": decision,
            "vacancies": [
                VacancyLabel(
                    start_line=1,
                    end_line=2,
                    title="Backend Developer",
                    tech_relevance="yes",
                    market_scope="kenya",
                    market_scope_basis="source_curation",
                ).model_dump(mode="json")
            ]
            if decision == "job_alert"
            else [],
        }
    )


def test_freeze_is_stable_and_keeps_exact_repeated_text_together(tmp_path: Path) -> None:
    alerts_path, candidates_path, quarantine_path, sample_path, alerts = _inputs(tmp_path)
    split_path = tmp_path / "split.jsonl"
    result = freeze_split(
        alerts_path, candidates_path, quarantine_path, sample_path, split_path, holdout_target=1
    )
    assignments = {row.message_key: row for row in read_jsonl(split_path, SplitAssignment)}

    assert result["counts"]["development"] == 2
    assert assignments[alerts[0].message_key].partition == "development"
    assert assignments[alerts[1].message_key].partition == "development"
    assert sum(row.partition == "holdout" for row in assignments.values()) == 1
    with pytest.raises(ValueError, match="already exists"):
        freeze_split(
            alerts_path,
            candidates_path,
            quarantine_path,
            sample_path,
            split_path,
            holdout_target=1,
        )


def test_builder_only_exports_reviewed_spans_and_rejects_holdout_labels(tmp_path: Path) -> None:
    alerts_path, candidates_path, quarantine_path, sample_path, alerts = _inputs(tmp_path)
    split_path = tmp_path / "split.jsonl"
    labels_path = tmp_path / "labels.jsonl"
    output_path = tmp_path / "canonical.jsonl"
    report_path = tmp_path / "report.json"
    freeze_split(
        alerts_path, candidates_path, quarantine_path, sample_path, split_path, holdout_target=1
    )
    write_jsonl(labels_path, [_label(alerts[0]), _label(alerts[1], decision="not_job")])

    report = build_canonical_dataset(
        alerts_path,
        candidates_path,
        quarantine_path,
        split_path,
        labels_path,
        output_path,
        report_path,
    )
    rows = read_jsonl(output_path, CanonicalVacancy)
    assert report["human_verified_vacancies"] == 1
    assert report["never_labelled_alerts"] == 4
    assert report["ready_for_skill_model_training"] is False
    assert rows[0].description_text == alerts[0].text
    assert rows[0].partition == "development"
    assert rows[0].observed_at == alerts[0].sent_at
    assert rows[0].posting_date is None
    assert rows[0].market_scope_basis == "source_curation"
    assert alerts[2].text not in output_path.read_text()

    holdout_key = next(
        row.message_key
        for row in read_jsonl(split_path, SplitAssignment)
        if row.partition == "holdout"
    )
    holdout_alert = next(alert for alert in alerts if alert.message_key == holdout_key)
    write_jsonl(labels_path, [_label(alerts[0]), _label(holdout_alert)])
    with pytest.raises(ValueError, match="Holdout labels"):
        build_canonical_dataset(
            alerts_path,
            candidates_path,
            quarantine_path,
            split_path,
            labels_path,
            output_path,
            report_path,
        )


def test_builder_rejects_a_changed_frozen_split(tmp_path: Path) -> None:
    alerts_path, candidates_path, quarantine_path, sample_path, alerts = _inputs(tmp_path)
    split_path = tmp_path / "split.jsonl"
    labels_path = tmp_path / "labels.jsonl"
    freeze_split(
        alerts_path, candidates_path, quarantine_path, sample_path, split_path, holdout_target=1
    )
    write_jsonl(labels_path, [_label(alerts[0])])
    split_path.write_text(split_path.read_text() + "\n")

    with pytest.raises(ValueError, match="checksum"):
        build_canonical_dataset(
            alerts_path,
            candidates_path,
            quarantine_path,
            split_path,
            labels_path,
            tmp_path / "canonical.jsonl",
            tmp_path / "report.json",
        )
