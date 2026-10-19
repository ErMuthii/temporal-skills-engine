"""Synthetic blind holdout review, offset validation, and access controls."""

import hashlib
import json

import pytest

from skillgap.api.main import app
from skillgap.api.routes.skill_test_review import get_repository
from skillgap.core.config import settings
from skillgap.market.skill_test_review import SkillTestReviewRepository


def fixture_repository(tmp_path):
    sample_id = "a" * 64
    directory = tmp_path / "processed" / "skill_test_samples" / "evaluations" / sample_id
    directory.mkdir(parents=True)
    rows = [
        {"posting_key": "1" * 64, "title": "Platform engineer",
         "posted_at": "2026-06-01", "description_text": "Build 🚀 with Python.\u2028Line two",
         "predictions": [{"start_char": 13, "skill_id": "skill:python"}],
         "stratum": "software:2026-06"},
        {"posting_key": "2" * 64, "title": "Receptionist",
         "posted_at": "2026-06-02", "description_text": "Welcome visitors.",
         "predictions": [], "stratum": "zero-detection"},
    ]
    sample_text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    (directory / "sample.jsonl").write_text(sample_text, encoding="utf-8")
    (directory / "manifest.json").write_text(json.dumps({
        "version": "openjob-independent-review/v1", "sample_id": sample_id,
        "sample_count": 2, "source_complete": True,
        "sample_sha256": hashlib.sha256(sample_text.encode()).hexdigest(),
        "heldout_posting_keys": [row["posting_key"] for row in rows],
    }), encoding="utf-8")
    taxonomy_file = tmp_path / "taxonomy.json"
    taxonomy_file.write_text(json.dumps({"version": "test-v1", "terms": [
        {"id": "skill:python", "name": "Python", "aliases": ["Python 3"]},
    ]}), encoding="utf-8")
    return SkillTestReviewRepository(tmp_path, sample_id, taxonomy_file)


def test_blind_sample_save_revise_and_export(tmp_path):
    repo = fixture_repository(tmp_path)
    assert repo.status() == {"sample_id": "a" * 64, "total": 2, "labelled": 0, "pending": 2}
    first = repo.next_item()
    assert "predictions" not in first and "stratum" not in first
    assert "predictions" not in repo.get_item(first["posting_key"])
    assert repo.skills() == [{"id": "skill:python", "name": "Python", "aliases": ["Python 3"]}]
    start = first["description_text"].index("Python")
    mention = {"start_char": start, "end_char": start + 6, "skill_id": "skill:python"}
    saved = repo.save(first["posting_key"], first["source_text_sha256"], True,
                      [mention], "explicit", 0)
    assert saved["label"]["gold_mentions"] == [mention]
    assert saved["label"]["revision"] == 1
    assert repo.status()["pending"] == 1
    assert len(repo.reviewed_items()) == 1
    assert "predictions" not in repo.export_reviews()
    with pytest.raises(FileExistsError):
        repo.save(first["posting_key"], first["source_text_sha256"], True, [], "", 0)
    assert repo.save(first["posting_key"], first["source_text_sha256"], True,
                     [mention], "revised", 1)["label"]["revision"] == 2
    second = repo.next_item()
    repo.save(second["posting_key"], second["source_text_sha256"], False, [], "", 0)
    assert repo.status()["pending"] == 0
    assert repo.next_item() is None
    assert len(repo.export_reviews().splitlines()) == 2


def test_rejects_invalid_or_stale_spans(tmp_path):
    repo = fixture_repository(tmp_path)
    item = repo.next_item()
    key, source_hash = item["posting_key"], item["source_text_sha256"]
    with pytest.raises(ValueError, match="Source text changed"):
        repo.save(key, "0" * 64, True, [], "", 0)
    bad = {"start_char": 0, "end_char": 999, "skill_id": "skill:python"}
    with pytest.raises(ValueError, match="Invalid"):
        repo.save(key, source_hash, True, [bad], "", 0)
    bad = {"start_char": 13, "end_char": 19, "skill_id": "skill:unknown"}
    with pytest.raises(ValueError, match="Invalid"):
        repo.save(key, source_hash, True, [bad], "", 0)
    with pytest.raises(ValueError, match="nontechnical"):
        repo.save(key, source_hash, False, [bad], "", 0)


def test_stale_saved_review_is_not_counted(tmp_path):
    repo = fixture_repository(tmp_path)
    item = repo.next_item()
    repo.save(item["posting_key"], item["source_text_sha256"], True, [], "", 0)
    path = repo.directory / "human-reviews.jsonl"
    review = json.loads(path.read_text(encoding="utf-8"))
    review["source_text_sha256"] = "0" * 64
    path.write_text(json.dumps(review) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="stale"):
        repo.status()


def test_review_api_is_private_and_excludes_predictions(tmp_path, client, monkeypatch):
    repo = fixture_repository(tmp_path)
    monkeypatch.setattr(settings, "annotation_review_enabled", False)
    assert client.get("/api/v1/skill-test-review/status").status_code == 404
    monkeypatch.setattr(settings, "annotation_review_enabled", True)
    monkeypatch.setattr(settings, "environment", "production")
    assert client.get("/api/v1/skill-test-review/status").status_code == 404
    monkeypatch.setattr(settings, "environment", "development")
    app.dependency_overrides[get_repository] = lambda: repo
    try:
        response = client.get("/api/v1/skill-test-review/next")
        assert response.status_code == 200
        assert response.headers["cache-control"] == "private, no-store"
        assert "predictions" not in response.text and "stratum" not in response.text
        item = response.json()
        start = item["description_text"].index("Python")
        payload = {"source_text_sha256": item["source_text_sha256"],
                   "technical_role": True, "gold_mentions": [
                       {"start_char": start, "end_char": start + 6,
                        "skill_id": "skill:python"}], "expected_revision": 0}
        saved = client.put(f"/api/v1/skill-test-review/items/{item['posting_key']}/label",
                           json=payload)
        assert saved.status_code == 200
        assert saved.json()["label"]["gold_mentions"][0]["start_char"] == start
        assert client.put(f"/api/v1/skill-test-review/items/{item['posting_key']}/label",
                          json=payload).status_code == 409
        assert "predictions" not in client.get("/api/v1/skill-test-review/export").text
    finally:
        app.dependency_overrides.pop(get_repository, None)
