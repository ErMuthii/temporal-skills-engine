"""The curriculum gap API serves prepared reports to administrators only."""

import json

import pytest
from fastapi.testclient import TestClient
from test_curriculum import COURSES, PROGRAMME, VOCABULARY, _market

from skillgap.api.main import app
from skillgap.core.config import settings
from skillgap.market.curriculum import build_gap_report, write_gap_report


@pytest.fixture
def data_root(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "annotation_data_root", tmp_path)
    return tmp_path / "processed" / "curriculum_gap"


def test_no_prepared_analysis_gives_a_clear_404_and_an_empty_list(client, data_root):
    assert client.get("/api/v1/curriculum/gaps").json() == {"items": []}
    response = client.get("/api/v1/curriculum/gap")
    assert response.status_code == 404 and "make curriculum-analyze" in response.json()["detail"]


def test_the_newest_analysis_is_served_with_its_validated_summary(client, data_root):
    gap = build_gap_report(_market(), COURSES, VOCABULARY, PROGRAMME)
    write_gap_report(gap, data_root)
    listed = client.get("/api/v1/curriculum/gaps").json()["items"]
    assert [item["gap_id"] for item in listed] == [gap["gap_id"]]
    assert listed[0]["source_kind"] == "synthetic_example"
    response = client.get("/api/v1/curriculum/gap")
    assert response.status_code == 200 and response.headers["cache-control"] == "private, no-store"
    body = response.json()
    assert body["explanation"]["validated"] is True and body["coverage"]["covered"] == 3
    assert client.get(f"/api/v1/curriculum/gap?gap_id={gap['gap_id']}").json()["gap_id"] == (
        gap["gap_id"])


def test_ids_are_validated_before_they_touch_the_filesystem(client, data_root):
    assert client.get("/api/v1/curriculum/gap?gap_id=../../etc/passwd").status_code == 422
    assert client.get("/api/v1/curriculum/gap?gap_id=" + "a" * 64).status_code == 404
    data_root.mkdir(parents=True)
    (data_root / "latest.json").write_text(json.dumps({"gap_id": "../x"}))
    assert client.get("/api/v1/curriculum/gap").status_code == 404


def test_only_administrators_can_read_curriculum_reports(monkeypatch):
    monkeypatch.setattr(settings, "clerk_secret_key", None)
    monkeypatch.setattr(settings, "clerk_jwt_key", None)
    with TestClient(app) as anonymous:  # no dependency overrides
        for path in ("/api/v1/curriculum/gap", "/api/v1/curriculum/gaps"):
            assert anonymous.get(path).status_code in (401, 403, 503)
