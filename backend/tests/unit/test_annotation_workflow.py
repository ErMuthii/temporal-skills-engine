from __future__ import annotations

from email.message import EmailMessage
from pathlib import Path

import pytest

from skillgap.annotation.audit import audit_formats
from skillgap.annotation.evaluation import evaluate_sample
from skillgap.annotation.io import read_jsonl, write_jsonl
from skillgap.annotation.models import AlertAnnotation, SampleItem, VacancyLabel
from skillgap.annotation.review import review_next
from skillgap.annotation.sampling import create_sample
from skillgap.annotation.scope_migration import backfill_scope_basis
from skillgap.preprocessing.models import QuarantineRecord, StagedEmailAlertInput
from skillgap.preprocessing.vacancy_splitter import split_alert


def make_alert(index: int, year: int, text: str) -> StagedEmailAlertInput:
    return StagedEmailAlertInput(
        schema_version="email-alert/v1",
        message_key=f"{index:064x}",
        sent_at=f"{year}-01-29T12:00:00+00:00",
        subject=f"Synthetic career alert {index}",
        sender_domain="example.org",
        text=text,
        links=[],
        content_hash=f"{index + 100:064x}",
        source_message_index=index,
        truncated=False,
        warnings=[],
    )


def build_inputs(directory: Path) -> tuple[Path, Path, Path, list[StagedEmailAlertInput]]:
    alerts = [
        make_alert(
            1,
            2024,
            "1. Backend Developer\nPython APIs in Nairobi.\n"
            "2. Data Analyst\nSQL reporting in Nairobi.",
        ),
        make_alert(2, 2025, "Role: Cloud Engineer\nDevelop cloud systems in Kenya."),
        make_alert(3, 2024, "A general weekly circular with no role headings."),
        make_alert(4, 2025, "Apply for a single software internship in Nairobi."),
    ]
    alerts_path = directory / "alerts.jsonl"
    candidates_path = directory / "candidates.jsonl"
    quarantine_path = directory / "quarantine.jsonl"
    write_jsonl(alerts_path, alerts)
    write_jsonl(
        candidates_path,
        [candidate for alert in alerts for candidate in split_alert(alert).candidates],
    )
    write_jsonl(quarantine_path, [])
    return alerts_path, candidates_path, quarantine_path, alerts


def test_sample_is_seeded_balanced_and_protected_from_overwrite(tmp_path: Path) -> None:
    alerts_path, candidates_path, quarantine_path, alerts = build_inputs(tmp_path)
    sample_path = tmp_path / "sample.jsonl"

    result = create_sample(alerts_path, candidates_path, quarantine_path, sample_path, target=3)
    sample = read_jsonl(sample_path, SampleItem)

    assert result["selected"] == 3
    assert {item.message_key for item in sample} >= {alerts[0].message_key, alerts[1].message_key}
    assert {item.source_year for item in sample} == {"2024", "2025"}
    assert "Backend Developer" not in sample_path.read_text()
    with pytest.raises(ValueError, match="already exists"):
        create_sample(alerts_path, candidates_path, quarantine_path, sample_path, target=3)


def test_review_saves_resumable_labels_and_evaluation_scores_boundaries(tmp_path: Path) -> None:
    alerts_path, candidates_path, quarantine_path, alerts = build_inputs(tmp_path)
    sample_path = tmp_path / "sample.jsonl"
    labels_path = tmp_path / "labels.jsonl"
    create_sample(alerts_path, candidates_path, quarantine_path, sample_path, target=4)

    responses = iter(
        [
            "j",
            "2",
            "1",
            "2",
            "Backend Developer",
            "y",
            "k",
            "c",
            "",
            "3",
            "4",
            "Data Analyst",
            "y",
            "k",
            "r",
            "",
        ]
    )
    summary = review_next(
        alerts_path,
        sample_path,
        labels_path,
        message_key=alerts[0].message_key,
        input_fn=lambda _prompt: next(responses),
    )
    assert summary["total_labelled"] == 1
    with pytest.raises(ValueError, match="already labelled"):
        review_next(alerts_path, sample_path, labels_path, message_key=alerts[0].message_key)

    not_job = iter(["n"])
    review_next(
        alerts_path,
        sample_path,
        labels_path,
        message_key=alerts[1].message_key,
        input_fn=lambda _prompt: next(not_job),
    )
    labels = read_jsonl(labels_path, AlertAnnotation)
    assert len(labels) == 2
    assert labels[0].vacancies[0].posting_date is None
    assert labels[0].vacancies[0].market_scope_basis == "source_curation"

    report = evaluate_sample(sample_path, labels_path, candidates_path)
    assert report["assessed"] == 2
    assert report["pending"] == 2
    assert report["exact_count_accuracy"] == 0.5
    assert report["boundary_precision"] == 1.0
    assert report["boundary_recall"] == 1.0
    assert report["title_exact_match_rate_on_count_correct_alerts"] == 1.0
    assert report["gold_market_scope"] == {"kenya": 2}
    assert report["gold_market_scope_basis"] == {
        "source_curation": 1,
        "explicit_in_role": 1,
    }
    assert report["gold_explicit_market_scope"] == {"kenya": 1}


def test_quarantined_alert_is_excluded_from_sampling(tmp_path: Path) -> None:
    alerts_path, candidates_path, quarantine_path, alerts = build_inputs(tmp_path)
    write_jsonl(
        quarantine_path,
        [
            QuarantineRecord(
                source_line_number=2,
                source_message_key=alerts[1].message_key,
                source_message_index=2,
                source_sent_at=alerts[1].sent_at,
                source_subject=alerts[1].subject,
                reason_codes=["message_exceeded_size_limit"],
                recovery_action="Review the source message.",
            )
        ],
    )
    sample_path = tmp_path / "sample.jsonl"
    create_sample(alerts_path, candidates_path, quarantine_path, sample_path, target=4)

    keys = {item.message_key for item in read_jsonl(sample_path, SampleItem)}
    assert alerts[1].message_key not in keys
    assert len(keys) == 3


def test_deferred_alert_moves_review_forward_and_can_be_revisited(tmp_path: Path) -> None:
    alerts_path, candidates_path, quarantine_path, _alerts = build_inputs(tmp_path)
    sample_path = tmp_path / "sample.jsonl"
    labels_path = tmp_path / "labels.jsonl"
    create_sample(alerts_path, candidates_path, quarantine_path, sample_path, target=4)

    first = review_next(alerts_path, sample_path, labels_path, input_fn=lambda _prompt: "s")
    assert first["total_deferred"] == 1
    deferred_key = read_jsonl(labels_path, AlertAnnotation)[0].message_key

    second = review_next(alerts_path, sample_path, labels_path, input_fn=lambda _prompt: "n")
    assert second["total_labelled"] == 1
    assert read_jsonl(labels_path, AlertAnnotation)[1].message_key != deferred_key

    revised = review_next(
        alerts_path,
        sample_path,
        labels_path,
        message_key=deferred_key,
        replace=True,
        input_fn=lambda _prompt: "n",
    )
    assert revised["total_deferred"] == 0
    assert revised["total_labelled"] == 2


def test_fallback_review_only_selects_fallback_alerts(tmp_path: Path) -> None:
    alerts_path, candidates_path, quarantine_path, _alerts = build_inputs(tmp_path)
    sample_path = tmp_path / "sample.jsonl"
    labels_path = tmp_path / "labels.jsonl"
    create_sample(alerts_path, candidates_path, quarantine_path, sample_path, target=4)
    sample = read_jsonl(sample_path, SampleItem)
    fallback_keys = {item.message_key for item in sample if item.stratum == "fallback"}

    result = review_next(
        alerts_path,
        sample_path,
        labels_path,
        stratum="fallback",
        input_fn=lambda _prompt: "n",
    )
    assert result["remaining_in_filter"] == len(fallback_keys) - 1
    assert read_jsonl(labels_path, AlertAnnotation)[0].message_key in fallback_keys
    with pytest.raises(ValueError, match="outside the selected stratum"):
        review_next(
            alerts_path,
            sample_path,
            labels_path,
            message_key=next(item.message_key for item in sample if item.stratum != "fallback"),
            stratum="fallback",
        )


def test_format_audit_exports_only_aggregate_cues(tmp_path: Path) -> None:
    alerts_path, candidates_path, quarantine_path, alerts = build_inputs(tmp_path)
    sample_path = tmp_path / "sample.jsonl"
    output_path = tmp_path / "audit.json"
    create_sample(alerts_path, candidates_path, quarantine_path, sample_path, target=4)
    report = audit_formats(alerts_path, sample_path, output_path)

    assert report["sampled_messages"] == 4
    assert report["staged_text_by_stratum"]["explicit_multi"]["messages"] == 1
    assert (
        report["staged_text_by_stratum"]["explicit_multi"]["feature_presence"][
            "two_or_more_numbered_lines"
        ]
        == 1
    )
    exported = output_path.read_text()
    assert "Backend Developer" not in exported
    assert alerts[0].message_key not in exported
    assert "example.org" not in exported


def test_format_audit_can_count_matching_original_html(tmp_path: Path) -> None:
    message = EmailMessage()
    message["Message-ID"] = "<synthetic@example.org>"
    message["From"] = "Sender <sender@example.org>"
    message["Subject"] = "Synthetic alert"
    message["Date"] = "Tue, 02 Jan 2024 12:00:00 +0000"
    message.set_content("Two roles may appear here.")
    message.add_alternative(
        "<html><body><h2>Roles</h2><ul><li>One</li><li>Two</li></ul></body></html>",
        subtype="html",
    )
    mbox_path = tmp_path / "source.mbox"
    mbox_path.write_bytes(
        b"From sender@example.org Tue Jan  2 12:00:00 2024\n" + message.as_bytes()
    )
    from skillgap.ingestion.email.extractor import extract_staged_alert
    from skillgap.ingestion.email.mbox_reader import iter_messages

    alert = extract_staged_alert(next(iter_messages(mbox_path)))
    alerts_path = tmp_path / "alerts.jsonl"
    sample_path = tmp_path / "sample.jsonl"
    output_path = tmp_path / "audit.json"
    write_jsonl(alerts_path, [StagedEmailAlertInput.model_validate(alert.to_dict())])
    write_jsonl(
        sample_path,
        [
            SampleItem(
                message_key=alert.message_key,
                source_content_hash=alert.content_hash,
                source_message_index=1,
                source_year="2024",
                stratum="fallback",
                predicted_count=1,
            )
        ],
    )

    report = audit_formats(alerts_path, sample_path, output_path, mbox_path=mbox_path)
    cues = report["original_mime_by_stratum"]["fallback"]["feature_presence"]
    assert cues["has_plain_and_html"] == 1
    assert cues["html_has_heading_tags"] == 1
    assert cues["html_has_multiple_list_items"] == 1
    assert "sender@example.org" not in output_path.read_text()


def test_scope_backfill_keeps_a_verifiable_backup(tmp_path: Path) -> None:
    labels_path = tmp_path / "labels.jsonl"
    backup_path = tmp_path / "labels.before_scope_basis.jsonl"
    write_jsonl(
        labels_path,
        [
            AlertAnnotation(
                message_key="a" * 64,
                source_content_hash="b" * 64,
                annotated_at="2026-01-29T12:00:00+00:00",
                decision="job_alert",
                vacancies=[
                    VacancyLabel(
                        start_line=1,
                        end_line=2,
                        title="Backend Developer",
                        tech_relevance="yes",
                        market_scope="kenya",
                    ),
                    VacancyLabel(
                        start_line=3,
                        end_line=4,
                        title="Data Analyst",
                        tech_relevance="yes",
                        market_scope="unclear",
                    ),
                ],
            )
        ],
    )
    original = labels_path.read_bytes()
    preview = backfill_scope_basis(labels_path, backup_path=backup_path)
    assert preview["changes"] == {
        "kenya_to_source_curation": 1,
        "unclear_to_unknown": 1,
    }
    assert labels_path.read_bytes() == original
    assert not backup_path.exists()

    result = backfill_scope_basis(labels_path, backup_path=backup_path, apply=True)
    assert result["applied"] is True
    assert backup_path.read_bytes() == original
    migrated = read_jsonl(labels_path, AlertAnnotation)[0]
    assert migrated.vacancies[0].market_scope_basis == "source_curation"
    assert migrated.vacancies[1].market_scope_basis == "unknown"
    with pytest.raises(ValueError, match="Backup already exists"):
        backfill_scope_basis(labels_path, backup_path=backup_path, apply=True)
