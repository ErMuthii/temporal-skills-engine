"""Synthetic-only coverage for the opt-in review HTTP flow."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from skillgap.annotation.io import read_jsonl, write_jsonl
from skillgap.annotation.models import AlertAnnotation, SampleItem
from skillgap.annotation.repository import ReviewRepository
from skillgap.api.main import app
from skillgap.api.routes.annotations import get_review_repository
from skillgap.core.config import settings
from skillgap.preprocessing.models import StagedEmailAlertInput


def _prepare_review_data(root: Path) -> tuple[ReviewRepository, str, str]:
    alerts: list[StagedEmailAlertInput] = []
    sample: list[SampleItem] = []
    for index, stratum, body in (
        (1, "explicit_single", "Role: Cloud Engineer\nKenya role."),
        (2, "fallback", "Backend Developer\nBuild APIs.\nData Analyst\nUse SQL."),
    ):
        key = f"{index:064x}"
        content_hash = f"{index + 100:064x}"
        alerts.append(
            StagedEmailAlertInput(
                schema_version="email-alert/v1",
                message_key=key,
                sent_at="2024-01-29T12:00:00+00:00",
                subject=f"Synthetic alert {index}",
                sender_domain="example.org",
                text=body,
                links=[],
                content_hash=content_hash,
                source_message_index=index,
                truncated=False,
                warnings=[],
            )
        )
        sample.append(
            SampleItem(
                message_key=key,
                source_content_hash=content_hash,
                source_message_index=index,
                source_year="2024",
                stratum=stratum,
                predicted_count=1,
            )
        )
    repository = ReviewRepository(root)
    write_jsonl(repository.alerts_path, alerts)
    write_jsonl(repository.sample_path, sample)
    return repository, alerts[0].message_key, alerts[1].message_key


def test_review_api_is_disabled_by_default(client: TestClient, monkeypatch) -> None:
    monkeypatch.setattr(settings, "annotation_review_enabled", False)
    assert client.get("/api/v1/annotations/status").status_code == 404


def test_review_api_stays_disabled_in_production(client: TestClient, monkeypatch) -> None:
    monkeypatch.setattr(settings, "annotation_review_enabled", True)
    monkeypatch.setattr(settings, "environment", "production")
    assert client.get("/api/v1/annotations/status").status_code == 404


def test_review_api_fallback_save_and_revision(
    tmp_path: Path, client: TestClient, monkeypatch
) -> None:
    repository, explicit_key, fallback_key = _prepare_review_data(tmp_path)
    monkeypatch.setattr(settings, "annotation_review_enabled", True)
    monkeypatch.setattr(settings, "environment", "development")
    app.dependency_overrides[get_review_repository] = lambda: repository
    try:
        pending = client.get("/api/v1/annotations/next").json()
        assert pending["message_key"] == fallback_key
        assert "predicted_count" not in pending
        assert pending["lines"][0] == "Backend Developer"

        bad = client.put(
            f"/api/v1/annotations/items/{fallback_key}/label",
            json={
                "decision": "job_alert",
                "vacancies": [
                    {
                        "start_line": 1,
                        "end_line": 99,
                        "title": "Backend Developer",
                        "tech_relevance": "yes",
                        "market_scope": "kenya",
                        "market_scope_basis": "source_curation",
                    }
                ],
            },
        )
        assert bad.status_code == 422
        assert not repository.labels_path.exists()

        saved = client.put(
            f"/api/v1/annotations/items/{fallback_key}/label",
            json={
                "decision": "job_alert",
                "vacancies": [
                    {
                        "start_line": 1,
                        "end_line": 2,
                        "title": "Backend Developer",
                        "tech_relevance": "yes",
                        "market_scope": "kenya",
                        "market_scope_basis": "source_curation",
                    },
                    {
                        "start_line": 3,
                        "end_line": 4,
                        "title": "Data Analyst",
                        "tech_relevance": "yes",
                        "market_scope": "kenya",
                        "market_scope_basis": "explicit_in_role",
                    },
                ],
            },
        )
        assert saved.status_code == 200
        assert saved.json()["label"]["vacancies"][0]["market_scope_basis"] == "source_curation"
        assert saved.json()["label"]["source_content_hash"] == f"{102:064x}"
        assert client.get("/api/v1/annotations/next").json() is None
        assert (
            client.get("/api/v1/annotations/next?stratum=all").json()["message_key"] == explicit_key
        )
        assert (
            client.get("/api/v1/annotations/status").json()["by_stratum"]["fallback"]["labelled"]
            == 1
        )

        duplicate = client.put(
            f"/api/v1/annotations/items/{fallback_key}/label",
            json={"decision": "unclear", "vacancies": []},
        )
        assert duplicate.status_code == 409
        revised = client.put(
            f"/api/v1/annotations/items/{fallback_key}/label?replace=true",
            json={"decision": "unclear", "vacancies": []},
        )
        assert revised.status_code == 200
        assert (
            client.get(f"/api/v1/annotations/items/{fallback_key}").json()["label"]["decision"]
            == "unclear"
        )
        assert len(client.get("/api/v1/annotations/labelled").json()) == 1
        assert len(read_jsonl(repository.labels_path, AlertAnnotation)) == 1
    finally:
        app.dependency_overrides.clear()
