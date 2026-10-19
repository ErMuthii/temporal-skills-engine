"""Blind eligibility review uses only synthetic job descriptions."""

import hashlib
import json

import pytest

from skillgap.api.main import app
from skillgap.api.routes.eligibility import get_repository
from skillgap.core.config import settings
from skillgap.market.eligibility_eval import ELIGIBILITY_REVIEW_VERSION
from skillgap.market.eligibility_review import EligibilityReviewRepository


def sample() -> tuple[dict, str]:
    rows = [
        {"posting_key": f"{index:064x}", "source_row_sha256": f"{index + 10:064x}",
         "title": title, "description_text": description,
         "posted_at": "2026-05-01T00:00:00+00:00", "stratum": "accepted",
         "predicted_role_family": "software_engineering"}
        for index, title, description in (
            (1, "Python Developer", "Build APIs in Python."),
            (2, "Retail Supervisor", "Use a point-of-sale system."),
            (3, "React Engineer", "Build UI in React."),
        )
    ]
    text = "".join(json.dumps(row) + "\n" for row in rows)
    manifest = {"version": ELIGIBILITY_REVIEW_VERSION, "sample_id": "a" * 64,
                "sample_count": len(rows), "source_complete": True,
                "sample_sha256": hashlib.sha256(text.encode()).hexdigest()}
    return manifest, text


def test_blind_review_and_export(tmp_path):
    repo = EligibilityReviewRepository(tmp_path)
    manifest, text = sample()
    assert repo.import_sample(manifest, text)["pending"] == 3
    assert repo.import_sample(manifest, text)["pending"] == 3
    first = repo.next_item()
    assert first["title"] == "Python Developer"
    assert "predicted_role_family" not in first
    assert "stratum" not in first
    assert "source_file_path" not in first
    with pytest.raises(ValueError, match="Finish every"):
        repo.export_reviews()
    with pytest.raises(ValueError, match="Source text has changed"):
        repo.save(first["posting_key"], "0" * 64, True, "")
    repo.save(first["posting_key"], first["source_row_sha256"], True, "Code role")
    with pytest.raises(FileExistsError):
        repo.save(first["posting_key"], first["source_row_sha256"], False, "")
    repo.save(first["posting_key"], first["source_row_sha256"], True, "Rechecked",
              replace=True)
    for technical in (False, True):
        item = repo.next_item()
        repo.save(item["posting_key"], item["source_row_sha256"], technical, "")
    assert repo.status()["pending"] == 0
    assert len(repo.export_reviews().splitlines()) == 3
    assert "predicted_role_family" not in repo.export_reviews()


def test_import_rejects_tampering_and_partial_source(tmp_path):
    repo = EligibilityReviewRepository(tmp_path)
    manifest, text = sample()
    with pytest.raises(ValueError, match="checksum"):
        repo.import_sample(manifest, text + " ")
    with pytest.raises(ValueError, match="complete-source"):
        repo.import_sample({**manifest, "source_complete": False}, text)
    duplicated = text + text.splitlines()[0] + "\n"
    altered = {**manifest, "sample_sha256": hashlib.sha256(duplicated.encode()).hexdigest(),
               "sample_count": 4}
    with pytest.raises(ValueError, match="duplicate"):
        repo.import_sample(altered, duplicated)


def test_review_api_admin_gate_and_blind_payload(tmp_path, client, monkeypatch):
    repo = EligibilityReviewRepository(tmp_path)
    manifest, text = sample()
    monkeypatch.setattr(settings, "annotation_review_enabled", False)
    assert client.get("/api/v1/eligibility-review/status").status_code == 404
    monkeypatch.setattr(settings, "annotation_review_enabled", True)
    monkeypatch.setattr(settings, "environment", "production")
    assert client.get("/api/v1/eligibility-review/status").status_code == 404
    monkeypatch.setattr(settings, "environment", "development")
    app.dependency_overrides[get_repository] = lambda: repo
    try:
        response = client.post("/api/v1/eligibility-review/sample",
                               json={"manifest": manifest, "sample_text": text})
        assert response.status_code == 200
        payload = client.get("/api/v1/eligibility-review/next").json()
        assert "predicted_role_family" not in payload
        assert "stratum" not in payload
        saved = client.put(f"/api/v1/eligibility-review/items/{payload['posting_key']}/label",
                           json={"source_row_sha256": payload["source_row_sha256"],
                                 "technical_role": True})
        assert saved.status_code == 200
        assert client.get("/api/v1/eligibility-review/export").status_code == 422
    finally:
        app.dependency_overrides.pop(get_repository, None)
