"""Source separation, failure accounting and scoring on synthetic email alerts."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import httpx
import pytest

from skillgap.annotation.boundary_benchmark import (
    BenchmarkEmail,
    JobSpan,
    Prediction,
    import_predictions,
    prepare_benchmark,
    score_benchmark,
)
from skillgap.annotation.dataset import SplitAssignment, freeze_split
from skillgap.annotation.groq_benchmark import (
    GroqHTTPFailure,
    _request,
    run_groq_benchmark,
)
from skillgap.annotation.io import read_jsonl, write_jsonl
from skillgap.annotation.models import AlertAnnotation, SampleItem, VacancyLabel
from skillgap.ingestion.manifest import sha256_file
from skillgap.preprocessing.models import StagedEmailAlertInput
from skillgap.preprocessing.vacancy_splitter import split_alert


def _fixture(root: Path) -> tuple[list[StagedEmailAlertInput], Path]:
    paths = {
        name: root / relative
        for name, relative in {
            "alerts": "staging/job_alert_emails.jsonl",
            "candidates": "processed/vacancy_candidates.jsonl",
            "quarantine": "staging/quarantined_email_alerts.jsonl",
            "sample": "annotations/review_sample.jsonl",
            "labels": "annotations/alert_labels.jsonl",
            "split": "annotations/frozen_alert_split.jsonl",
        }.items()
    }
    alerts: list[StagedEmailAlertInput] = []
    samples: list[SampleItem] = []
    labels: list[AlertAnnotation] = []
    candidates = []
    for index in range(1, 9):
        positive = index <= 4
        text = (
            f"*Company {index}*\n*Engineer {index}*\nUse Python."
            if positive
            else f"Student event {index}. No jobs advertised."
        )
        key = f"{index:064x}"
        alert = StagedEmailAlertInput(
            schema_version="email-alert/v1",
            message_key=key,
            sent_at="2026-01-01T00:00:00+00:00",
            subject=f"Synthetic {index}",
            sender_domain="example.org",
            text=text,
            links=[],
            content_hash=hashlib.sha256(text.encode()).hexdigest(),
            source_message_index=index,
            truncated=False,
            warnings=[],
        )
        alerts.append(alert)
        proposed = split_alert(alert).candidates
        candidates.extend(proposed)
        if index >= 7:
            continue  # Keep one source for the holdout and another for training.
        samples.append(
            SampleItem(
                message_key=key,
                source_content_hash=alert.content_hash,
                source_message_index=index,
                source_year="2026",
                stratum="explicit_single" if positive else "fallback",
                predicted_count=len(proposed),
            )
        )
        roles = (
            [
                VacancyLabel(
                    start_line=1,
                    end_line=3,
                    title=f"Engineer {index}",
                    tech_relevance="yes",
                    market_scope="unclear",
                    market_scope_basis="unknown",
                )
            ]
            if positive
            else []
        )
        labels.append(
            AlertAnnotation(
                message_key=key,
                source_content_hash=alert.content_hash,
                annotated_at="2026-10-12T00:00:00+00:00",
                decision="job_alert" if positive else "not_job",
                vacancies=roles,
            )
        )
    write_jsonl(paths["alerts"], alerts)
    write_jsonl(paths["candidates"], candidates)
    write_jsonl(paths["quarantine"], [])
    write_jsonl(paths["sample"], samples)
    freeze_split(
        paths["alerts"],
        paths["candidates"],
        paths["quarantine"],
        paths["sample"],
        paths["split"],
        holdout_target=1,
    )
    write_jsonl(paths["labels"], labels)
    return alerts, paths["labels"]


def test_prepare_excludes_holdout_and_keeps_requests_without_answers(tmp_path: Path) -> None:
    alerts, labels_path = _fixture(tmp_path)
    label_hash = sha256_file(labels_path)
    prepared = prepare_benchmark(tmp_path, target=6, calibration=2)
    directory = Path(prepared["benchmark_directory"])
    emails = read_jsonl(directory / "emails.jsonl", BenchmarkEmail)
    assert len(emails) == 6
    assert {email.cohort for email in emails} == {"calibration", "comparison"}
    assert sum(email.cohort == "comparison" for email in emails) == 4
    assert all(
        alert.message_key not in {email.message_key for email in emails} for alert in alerts[6:]
    )
    assert sha256_file(labels_path) == label_hash
    requests = json.loads((directory / "comparison-requests.json").read_text())["requests"]
    assert all("vacancies" not in request and "numbered_text" in request for request in requests)
    assert all(
        alert.text not in (directory / "comparison-requests.json").read_text()
        for alert in alerts[6:]
    )
    assert set(json.loads(Path(prepared["comparison_file"]).read_text())["methods"]) == {
        "baseline",
        "revised",
    }


def test_external_run_scores_missing_invalid_and_correct_negatives(tmp_path: Path) -> None:
    _fixture(tmp_path)
    prepared = prepare_benchmark(tmp_path, target=6, calibration=2)
    directory = Path(prepared["benchmark_directory"])
    emails = read_jsonl(directory / "emails.jsonl", BenchmarkEmail)
    references = {
        row.message_key: row for row in read_jsonl(directory / "references.jsonl", AlertAnnotation)
    }
    missing = next(
        email
        for email in emails
        if email.cohort == "comparison" and references[email.message_key].decision == "job_alert"
    )
    predictions = []
    for email in emails:
        if email.message_key == missing.message_key:
            continue
        reference = references[email.message_key]
        jobs = [
            JobSpan(
                start_line=row.start_line,
                end_line=row.end_line,
                title=row.title,
                company=None,
                company_line=None,
            )
            for row in reference.vacancies
        ]
        predictions.append(
            Prediction(
                message_key=email.message_key,
                source_content_hash=email.source_content_hash,
                status="success",
                jobs=jobs,
                review_flags=[],
            )
        )
    path = tmp_path / "predictions.jsonl"
    write_jsonl(path, predictions)
    imported = import_predictions(
        directory,
        path,
        provider="synthetic",
        model="fixture",
        prompt_sha256=prepared["prompt_sha256"],
    )
    report = json.loads(Path(imported["comparison_file"]).read_text())
    comparison = report["methods"]["external"]["comparison"]
    assert imported["status_counts"]["missing"] == 1
    assert comparison["coverage"] == 0.75
    assert comparison["job_recall"] < 1
    assert comparison["counts"]["correct_negative_emails"] == 1
    assert any(row["missed_jobs"] == 1 for row in comparison["emails"])
    assert all(
        row["status"] == "missing"
        for row in comparison["emails"]
        if row["message_key"] == missing.message_key
    )
    assert (
        score_benchmark(directory, run=Path(imported["run_directory"]))["methods"]["external"][
            "comparison"
        ]["coverage"]
        == 0.75
    )


def test_invalid_ranges_and_snapshot_changes_fail_closed(tmp_path: Path) -> None:
    _fixture(tmp_path)
    prepared = prepare_benchmark(tmp_path, target=6, calibration=2)
    directory = Path(prepared["benchmark_directory"])
    email = read_jsonl(directory / "emails.jsonl", BenchmarkEmail)[0]
    path = tmp_path / "invalid.jsonl"
    path.write_text(
        json.dumps(
            {
                "message_key": email.message_key,
                "source_content_hash": email.source_content_hash,
                "status": "success",
                "review_flags": [],
                "jobs": [
                    {
                        "start_line": 1,
                        "end_line": len(email.lines) + 1,
                        "title": "invented",
                        "company": None,
                        "company_line": None,
                    }
                ],
            }
        )
        + "\n"
    )
    imported = import_predictions(
        directory,
        path,
        provider="synthetic",
        model="fixture",
        prompt_sha256=prepared["prompt_sha256"],
    )
    assert imported["status_counts"]["invalid"] == 1
    with (directory / "baseline.jsonl").open("a") as stream:
        stream.write("\n")
    with pytest.raises(ValueError, match="artifacts changed"):
        score_benchmark(directory, run=Path(imported["run_directory"]))


def test_rejects_labels_outside_frozen_development_partition(tmp_path: Path) -> None:
    alerts, labels_path = _fixture(tmp_path)
    existing = read_jsonl(labels_path, AlertAnnotation)
    frozen = read_jsonl(tmp_path / "annotations/frozen_alert_split.jsonl", SplitAssignment)
    holdout_key = next(row.message_key for row in frozen if row.partition == "holdout")
    holdout = next(alert for alert in alerts if alert.message_key == holdout_key)
    existing.append(
        AlertAnnotation(
            message_key=holdout.message_key,
            source_content_hash=holdout.content_hash,
            annotated_at="2026-10-12T00:00:00+00:00",
            decision="not_job",
            vacancies=[],
        )
    )
    write_jsonl(labels_path, existing)
    with pytest.raises(ValueError, match="development emails"):
        prepare_benchmark(tmp_path, target=6, calibration=2)


def test_groq_preflight_is_local_and_sending_uses_only_request_data(tmp_path: Path) -> None:
    _fixture(tmp_path)
    prepared = prepare_benchmark(tmp_path, target=6, calibration=2)
    directory = Path(prepared["benchmark_directory"])
    seen: list[dict[str, object]] = []

    def fake_request(payload: dict[str, object], key: str) -> dict[str, object]:
        assert key == "synthetic-key"
        seen.append(payload)
        messages = payload["messages"]
        assert isinstance(messages, list)
        numbered_text = messages[1]["content"]
        assert isinstance(numbered_text, str)
        assert "vacancies" not in numbered_text and "source_content_hash" not in numbered_text
        assert payload["response_format"]["json_schema"]["strict"] is True
        assert payload["reasoning_effort"] == "low"
        assert set(payload["response_format"]["json_schema"]["schema"]["properties"]) == {"jobs"}
        jobs = (
            [
                {
                    "start_line": 1,
                    "end_line": 3,
                    "title": numbered_text.splitlines()[1].split(": ", 1)[1].strip("*"),
                }
            ]
            if "Engineer" in numbered_text
            else []
        )
        return {
            "choices": [
                {
                    "finish_reason": "stop",
                    "message": {
                        "content": json.dumps(
                            {
                                "jobs": jobs,
                            }
                        )
                    },
                }
            ],
            "usage": {"total_tokens": 123},
        }

    preflight = run_groq_benchmark(directory, request_fn=fake_request)
    assert preflight["network_calls"] == 0 and not seen
    sent = run_groq_benchmark(
        directory,
        send=True,
        api_key="synthetic-key",
        request_fn=fake_request,
        interval_seconds=0,
        sleep_fn=lambda _: None,
    )
    assert sent["network_calls"] == 2
    assert sent["status_counts"] == {"success": 2}
    assert len(seen) == 2
    output = Path(sent["predictions_file"])
    assert output.stat().st_mode & 0o777 == 0o600
    predictions = read_jsonl(output, Prediction)
    assert len(predictions) == 2
    assert all(job.company is None for row in predictions for job in row.jobs)
    metadata = json.loads(Path(sent["metadata_file"]).read_text())
    assert metadata["usage"]["total_tokens"] == 246
    assert len(metadata["per_email_usage"]) == 2
    with pytest.raises(ValueError, match="already exists"):
        run_groq_benchmark(
            directory,
            send=True,
            api_key="synthetic-key",
            request_fn=fake_request,
        )


def test_groq_retry_invalid_and_oversized_requests_fail_closed(tmp_path: Path) -> None:
    _fixture(tmp_path)
    prepared = prepare_benchmark(tmp_path, target=6, calibration=2)
    directory = Path(prepared["benchmark_directory"])
    attempts = 0

    def fake_request(_payload: dict[str, object], _key: str) -> dict[str, object]:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise GroqHTTPFailure(429, 1)
        return {
            "choices": [
                {
                    "finish_reason": "stop",
                    "message": {
                        "content": json.dumps(
                            {
                                "jobs": [],
                                "unexpected_metadata": "must be rejected",
                            }
                        )
                    },
                }
            ]
        }

    sent = run_groq_benchmark(
        directory,
        send=True,
        api_key="synthetic-key",
        request_fn=fake_request,
        interval_seconds=0,
        sleep_fn=lambda _: None,
    )
    assert sent["network_calls"] == 3
    assert sent["status_counts"] == {"invalid": 2}
    assert all(not row.jobs for row in read_jsonl(Path(sent["predictions_file"]), Prediction))
    oversized = run_groq_benchmark(
        directory,
        send=True,
        output=directory / "oversized.jsonl",
        api_key="synthetic-key",
        request_fn=fake_request,
        max_input_chars=1,
    )
    assert oversized["network_calls"] == 0
    assert oversized["status_counts"] == {"error": 2}


def test_groq_httpx_transport_and_safe_error_codes(monkeypatch: pytest.MonkeyPatch) -> None:
    responses = [
        httpx.Response(200, json={"choices": []}),
        httpx.Response(
            403,
            json={
                "error": {
                    "code": "model_permission_blocked_project",
                    "message": "Private provider message must not be logged",
                }
            },
        ),
        httpx.Response(403, text="error code: 1010"),
    ]

    def fake_post(url: str, **kwargs: object) -> httpx.Response:
        assert url == "https://api.groq.com/openai/v1/chat/completions"
        assert kwargs["headers"]["Authorization"] == "Bearer synthetic-key"
        return responses.pop(0)

    monkeypatch.setattr("skillgap.annotation.groq_benchmark.httpx.post", fake_post)
    assert _request({"model": "synthetic"}, "synthetic-key") == {"choices": []}
    with pytest.raises(GroqHTTPFailure) as restricted:
        _request({"model": "synthetic"}, "synthetic-key")
    assert restricted.value.code == "model_permission_blocked_project"
    assert "Private provider message" not in str(restricted.value)
    with pytest.raises(GroqHTTPFailure) as blocked:
        _request({"model": "synthetic"}, "synthetic-key")
    assert blocked.value.code == "cloudflare_1010"
