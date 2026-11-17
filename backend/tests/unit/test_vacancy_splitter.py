from __future__ import annotations

import json
from pathlib import Path

from skillgap.preprocessing.models import StagedEmailAlertInput
from skillgap.preprocessing.pipeline import split_staging_file
from skillgap.preprocessing.vacancy_splitter import split_alert


def staged_alert(
    text: str,
    *,
    subject: str = "Weekly technology opportunities",
    truncated: bool = False,
    warnings: list[str] | None = None,
) -> StagedEmailAlertInput:
    return StagedEmailAlertInput(
        schema_version="email-alert/v1",
        message_key="a" * 64,
        sent_at="2026-01-29T13:12:42+00:00",
        subject=subject,
        sender_domain="example.org",
        text=text,
        links=["https://jobs.example.org/openings"],
        content_hash="b" * 64,
        source_message_index=7,
        truncated=truncated,
        warnings=warnings or [],
    )


def test_splits_numbered_vacancies_and_preserves_provenance() -> None:
    alert = staged_alert(
        """Available roles

1. Backend Developer
Build APIs using Python and PostgreSQL for our Nairobi engineering team.
Candidates will collaborate with product and infrastructure teams.

2. Data Analyst
Analyse operational datasets using SQL and Power BI dashboards.
The analyst will present evidence to business stakeholders.
"""
    )

    result = split_alert(alert)

    assert len(result.candidates) == 2
    assert result.candidates[0].title_candidate == "Backend Developer"
    assert result.candidates[1].title_candidate == "Data Analyst"
    assert result.candidates[0].source_message_key == alert.message_key
    assert result.candidates[1].vacancy_ordinal == 2
    assert result.candidates[0].source_start_line == 1
    assert result.candidates[0].source_end_line == 6
    assert result.candidates[1].source_start_line == 7
    assert not result.used_fallback


def test_numbered_requirements_are_not_misclassified_as_vacancies() -> None:
    alert = staged_alert(
        """Software Engineer

Requirements:
1. Bachelor's degree in Computer Science
2. Three years of professional experience
3. Strong communication and collaboration skills
""",
        subject="Software Engineer opportunity",
    )

    result = split_alert(alert)

    assert len(result.candidates) == 1
    assert result.candidates[0].split_method == "single_alert_fallback"
    assert result.candidates[0].requires_review


def test_fallback_candidate_creates_a_review_issue() -> None:
    result = split_alert(
        staged_alert(
            "A growing company seeks a cloud engineer with AWS and Python skills.",
            subject="Cloud Engineer",
        )
    )

    assert len(result.candidates) == 1
    assert result.candidates[0].title_candidate == "Cloud Engineer"
    assert result.review_issues[0].candidate_key == result.candidates[0].candidate_key
    assert "no_explicit_vacancy_boundary" in result.review_issues[0].reason_codes


def test_starred_company_and_role_pairs_split_without_promoting_section_headings() -> None:
    alert = staged_alert(
        """Weekly opportunities

*Acme Labs*
*Backend Developer*
Build APIs in Python.
*Requirements*
Experience with PostgreSQL.

> *Mosaic Data*
> *Data Analyst*
Work with SQL and reporting.
*How to Apply*
Send an application before Friday.
"""
    )

    result = split_alert(alert)

    assert [row.title_candidate for row in result.candidates] == [
        "Backend Developer",
        "Data Analyst",
    ]
    assert [row.source_start_line for row in result.candidates] == [3, 9]
    assert [row.source_end_line for row in result.candidates] == [8, 13]
    assert all(row.split_method == "starred_company_role" for row in result.candidates)
    assert all(row.requires_review for row in result.candidates)
    assert "heuristic_company_role_boundary" in result.review_issues[0].reason_codes


def test_starred_section_headings_without_company_role_pair_stay_fallback() -> None:
    alert = staged_alert(
        """*Requirements*
*Bachelor's degree*
Two years of experience.

*How to Apply*
*Submit your CV*
Use the application portal.
"""
    )

    result = split_alert(alert)

    assert len(result.candidates) == 1
    assert result.candidates[0].split_method == "single_alert_fallback"


def test_blank_company_role_gap_and_multiple_roles_under_one_company() -> None:
    result = split_alert(
        staged_alert(
            "*Acme Labs*\n\n*Backend Developer*\nRequirements:\nUse Python.\n"
            "Work with the product team.\n\n*Data Analyst*\n*Qualifications*\nUse SQL."
        )
    )
    assert [row.title_candidate for row in result.candidates] == [
        "Backend Developer",
        "Data Analyst",
    ]
    assert [row.source_start_line for row in result.candidates] == [1, 8]
    assert all(row.requires_review for row in result.candidates)


def test_bold_requirement_role_words_do_not_create_extra_jobs() -> None:
    result = split_alert(
        staged_alert(
            "*Acme Labs*\n*Backend Developer*\nRequirements:\n*Cloud Engineer*\n"
            "Five years of experience.\n\n*Skills*\n*Database Administrator*\nUse SQL."
        )
    )
    assert len(result.candidates) == 1
    assert result.candidates[0].title_candidate == "Backend Developer"


def test_digest_sections_application_metadata_and_signatures_are_not_roles() -> None:
    result = split_alert(
        staged_alert(
            "*INTERNSHIPS*\n\n*Acme Labs*\n\n*Backend Developer*\nUse Python.\n\n"
            "*Application Deadline: Friday*\n\n*Apply Here*\n\n"
            "*EXPERIENCED HIRE ROLES*\n\n*Mosaic Data*\n\n*Data Analyst*\nUse SQL.\n\n"
            "Best,\n\n*Example Person*\n*Associate Manager*\nContact us."
        )
    )
    assert [row.title_candidate for row in result.candidates] == [
        "Backend Developer",
        "Data Analyst",
    ]


def test_file_pipeline_quarantines_truncated_and_invalid_records(tmp_path: Path) -> None:
    valid = staged_alert(
        "1. Backend Developer\nPython and PostgreSQL are required for this permanent role.",
        subject="Backend Developer",
    )
    truncated = staged_alert(
        "Partial content",
        truncated=True,
        warnings=["message_exceeded_size_limit"],
    )
    input_path = tmp_path / "alerts.jsonl"
    input_path.write_text(
        "\n".join(
            [
                json.dumps(valid.model_dump(mode="json")),
                json.dumps(truncated.model_dump(mode="json")),
                "{invalid-json",
            ]
        )
        + "\n"
    )
    output_path = tmp_path / "vacancies.jsonl"
    quarantine_path = tmp_path / "quarantine.jsonl"
    review_path = tmp_path / "review.jsonl"

    summary = split_staging_file(
        input_path,
        output_path,
        quarantine_path,
        review_path,
    )

    candidates = [json.loads(line) for line in output_path.read_text().splitlines()]
    quarantined = [json.loads(line) for line in quarantine_path.read_text().splitlines()]
    manifest = json.loads((tmp_path / "vacancies.jsonl.manifest.json").read_text())
    assert len(candidates) == 1
    assert len(quarantined) == 2
    assert summary["record_counts"]["alerts_quarantined"] == 2
    assert manifest["record_counts"]["candidates_written"] == 1
    assert "description_text" not in quarantined[0]
