from __future__ import annotations

import hashlib
from pathlib import Path

from fastapi.testclient import TestClient

from skillgap.annotation.dataset import CanonicalVacancy
from skillgap.annotation.io import read_jsonl, write_jsonl
from skillgap.annotation.skills import SkillAnnotation, SkillReviewRepository
from skillgap.api.main import app
from skillgap.api.routes.skill_annotations import get_skill_repository
from skillgap.core.config import settings


def _vacancy(index: int, text: str, *, tech: str = "yes") -> CanonicalVacancy:
    return CanonicalVacancy.model_validate(
        {
            "vacancy_key": f"{index:064x}",
            "source_message_key": f"{index + 100:064x}",
            "source_content_hash": f"{index + 200:064x}",
            "source_message_index": index,
            "source_start_line": 1,
            "source_end_line": 1,
            "source_text_hash": hashlib.sha256(text.encode()).hexdigest(),
            "partition": "development",
            "annotated_at": "2026-10-01T12:00:00+00:00",
            "observed_at": "2025-01-01T12:00:00+00:00",
            "posting_date": None,
            "posting_date_basis": "unknown",
            "title": "Synthetic role",
            "description_text": text,
            "tech_relevance": tech,
            "market_scope": "kenya",
            "market_scope_basis": "source_curation",
        }
    )


def test_skill_api_is_local_only(client: TestClient, monkeypatch) -> None:
    monkeypatch.setattr(settings, "annotation_review_enabled", False)
    assert client.get("/api/v1/skill-annotations/taxonomy").status_code == 404
    monkeypatch.setattr(settings, "annotation_review_enabled", True)
    monkeypatch.setattr(settings, "environment", "production")
    assert client.get("/api/v1/skill-annotations/status").status_code == 404


def test_skill_review_validates_exact_spans_and_can_revise(
    tmp_path: Path, client: TestClient, monkeypatch
) -> None:
    repository = SkillReviewRepository(tmp_path)
    vacancy = _vacancy(1, "Build APIs with Python and SQL.")
    write_jsonl(repository.vacancies_path, [vacancy, _vacancy(2, "Office work.", tech="no")])
    monkeypatch.setattr(settings, "annotation_review_enabled", True)
    monkeypatch.setattr(settings, "environment", "development")
    app.dependency_overrides[get_skill_repository] = lambda: repository
    try:
        assert client.get("/api/v1/skill-annotations/status").json()["total"] == 1
        assert client.get("/api/v1/skill-annotations/next").json()["vacancy_key"] == (
            vacancy.vacancy_key
        )
        taxonomy = client.get("/api/v1/skill-annotations/taxonomy").json()
        assert taxonomy["version"] == "local-skills/v3"
        assert {term["id"] for term in taxonomy["terms"]} >= {"skill:python", "skill:sql"}
        url = f"/api/v1/skill-annotations/items/{vacancy.vacancy_key}/label"
        bad = client.put(
            url,
            json={
                "decision": "annotated",
                "mentions": [
                    {
                        "start_char": 15,
                        "end_char": 21,
                        "surface": "Python",
                        "skill_id": "skill:python",
                        "requirement": "required",
                    }
                ],
            },
        )
        assert bad.status_code == 422
        assert not repository.labels_path.exists()
        start = vacancy.description_text.index("Python")
        saved = client.put(
            url,
            json={
                "decision": "annotated",
                "mentions": [
                    {
                        "start_char": start,
                        "end_char": start + len("Python"),
                        "surface": "Python",
                        "skill_id": "skill:python",
                        "requirement": "required",
                    }
                ],
            },
        )
        assert saved.status_code == 200
        assert saved.json()["label"]["source_text_hash"] == vacancy.source_text_hash
        assert client.get("/api/v1/skill-annotations/status").json()["annotated"] == 1
        assert client.get("/api/v1/skill-annotations/next").json() is None
        assert len(read_jsonl(repository.labels_path, SkillAnnotation)) == 1
        assert client.put(url, json={"decision": "deferred", "mentions": []}).status_code == 409
        revised = client.put(
            f"{url}?replace=true", json={"decision": "no_explicit_skills", "mentions": []}
        )
        assert revised.status_code == 200
        assert client.get("/api/v1/skill-annotations/status").json()["no_explicit_skills"] == 1
    finally:
        app.dependency_overrides.clear()


def test_unmapped_skill_label_is_preserved(tmp_path: Path) -> None:
    repository = SkillReviewRepository(tmp_path)
    vacancy = _vacancy(1, "Use a specialist platform named ToolX.")
    write_jsonl(repository.vacancies_path, [vacancy])
    start = vacancy.description_text.index("ToolX")
    from skillgap.annotation.skills import SkillMention

    label = repository.save(
        vacancy.vacancy_key,
        "annotated",
        [
            SkillMention(
                start_char=start,
                end_char=start + 5,
                surface="ToolX",
                unmapped_label="ToolX",
                requirement="mentioned",
            )
        ],
    )
    assert label.mentions[0].skill_id is None
    assert label.mentions[0].unmapped_label == "ToolX"
