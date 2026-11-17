"""Synthetic development review import, isolation, and route checks."""

import hashlib
import json

import pytest

from skillgap.api.main import app
from skillgap.api.routes.skill_development_review import get_repository
from skillgap.core.config import settings
from skillgap.market import skill_development_review
from skillgap.market.corpus import digest_json
from skillgap.market.skill_development_review import (
    DEVELOPMENT_CORPUS_ID,
    SkillDevelopmentReviewRepository,
)


def development_fixture(tmp_path, monkeypatch):
    rows = [
        {"posting_key": f"{index + 1:064x}", "title": f"Example {index}",
         "posted_at": "2026-06-01", "description_text": "Use Python.",
         "predictions": [{"text": "HIDDEN MODEL OUTPUT"}]}
        for index in range(48)
    ]
    keys = [row["posting_key"] for row in rows]
    seed = "synthetic-development"
    sample_id = digest_json([
        "openjob-independent-review/v1", DEVELOPMENT_CORPUS_ID, seed, keys,
    ])
    monkeypatch.setattr(skill_development_review, "DEVELOPMENT_SAMPLE_ID", sample_id)
    sample_text = "".join(json.dumps(row) + "\n" for row in rows)
    manifest = {
        "version": "openjob-independent-review/v1", "sample_id": sample_id,
        "corpus_id": DEVELOPMENT_CORPUS_ID, "source_complete": True,
        "sample_count": 48, "seed": seed, "excluded_sample_id": None,
        "sample_sha256": hashlib.sha256(sample_text.encode()).hexdigest(),
        "heldout_posting_keys": keys,
    }
    taxonomy_file = tmp_path / "taxonomy.json"
    taxonomy_file.write_text(json.dumps({"version": "test-v1", "terms": [
        {"id": "skill:python", "name": "Python", "aliases": []},
    ]}))
    repository = SkillDevelopmentReviewRepository(tmp_path, taxonomy_file)
    return repository, manifest, sample_text


def test_import_reviews_are_separate_from_blind_test(tmp_path, monkeypatch):
    repo, manifest, sample_text = development_fixture(tmp_path, monkeypatch)
    assert repo.import_sample(manifest, sample_text)["pending"] == 48
    assert "predictions" not in repo.next_item()
    first = repo.next_item()
    repo.save(first["posting_key"], first["source_text_sha256"], True,
              [{"start_char": 4, "end_char": 10, "skill_id": "skill:python"}],
              "explicit mention", 0)
    assert repo.status()["labelled"] == 1
    assert "HIDDEN MODEL OUTPUT" not in repo.export_reviews()
    assert not (tmp_path / "processed" / "skill_test_samples").exists()
    assert repo.import_sample(manifest, sample_text)["labelled"] == 1

    with pytest.raises(ValueError, match="original 48-posting"):
        repo.import_sample({**manifest, "sample_id": "f" * 64}, sample_text)
    with pytest.raises(ValueError, match="checksum"):
        repo.import_sample(manifest, sample_text.replace("Python", "Java"))


def test_development_review_route_requires_local_admin_mode(
    tmp_path, monkeypatch, client,
):
    repo, manifest, sample_text = development_fixture(tmp_path, monkeypatch)
    app.dependency_overrides[get_repository] = lambda: repo
    monkeypatch.setattr(settings, "annotation_review_enabled", False)
    try:
        assert client.get("/api/v1/skill-development-review/status").status_code == 404
        monkeypatch.setattr(settings, "annotation_review_enabled", True)
        monkeypatch.setattr(settings, "environment", "development")
        empty = client.get("/api/v1/skill-development-review/status")
        assert empty.status_code == 200 and empty.json()["sample_id"] is None
        response = client.post("/api/v1/skill-development-review/sample", json={
            "manifest": manifest, "sample_text": sample_text,
        })
        assert response.status_code == 200 and response.json()["total"] == 48
        item = client.get("/api/v1/skill-development-review/next")
        assert item.headers["cache-control"] == "private, no-store"
        assert "HIDDEN MODEL OUTPUT" not in item.text
        monkeypatch.setattr(settings, "environment", "production")
        assert client.get("/api/v1/skill-development-review/status").status_code == 404
    finally:
        app.dependency_overrides.pop(get_repository, None)
