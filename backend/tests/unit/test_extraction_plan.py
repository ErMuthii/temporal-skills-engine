import gzip
import hashlib
import json
from pathlib import Path

import pytest

from skillgap.market.extraction_plan import (
    SYSTEM_PROMPT,
    JobExtraction,
    grounded_result,
    inventory,
    unresolved_bucket,
)


def empty_result() -> dict:
    return {"is_tech": None, "eligibility_evidence": None, "role": None,
            "pathways": [], "languages": [], "tools": [], "skills": [],
            "libraries_frameworks": [], "certifications": []}


def test_grounding_and_nontech_invariants():
    row = {"title": "Platform engineer", "description_text": "Required: Python and Terraform."}
    result = {**empty_result(), "is_tech": True, "eligibility_evidence": "Platform engineer",
              "role": "Platform engineer", "pathways": ["cloud_platform", "devops_sre"],
              "languages": [{"text": "Python", "requirement": "required"}]}
    assert grounded_result(result, row).is_tech is True
    with pytest.raises(ValueError, match="exact source"):
        grounded_result({**result, "tools": [{"text": "AWS", "requirement": "mentioned"}]}, row)
    with pytest.raises(ValueError, match="Duplicate"):
        grounded_result({**result, "tools": result["languages"]}, row)
    with pytest.raises(ValueError, match="empty extraction"):
        grounded_result({**result, "is_tech": False}, row)
    assert grounded_result(empty_result(), row).is_tech is None
    schema = JobExtraction.model_json_schema()
    assert schema["additionalProperties"] is False
    assert set(schema["required"]) == set(schema["properties"])
    assert list(schema["properties"])[:2] == ["eligibility_evidence", "is_tech"]
    assert schema["required"][:2] == ["eligibility_evidence", "is_tech"]
    assert "For a tech or nontech decision, quote the primary work" in SYSTEM_PROMPT
    for pathway in schema["properties"]["pathways"]["items"]["enum"]:
        assert f"- {pathway}:" in SYSTEM_PROMPT


def test_unresolved_text_cannot_repair_missing_dates():
    row = {"title": "UX designer", "description_text": "Design interfaces. " * 20,
           "reason": "missing_valid_posting_date", "posted_at": None}
    assert unresolved_bucket(row) == "usable_text_metadata_repair"
    assert unresolved_bucket({**row, "description_text": ""}) == "missing_description"
    assert unresolved_bucket({**row, "description_truncated": True}) == (
        "truncated_description_requires_source_recovery"
    )
    assert unresolved_bucket({**row, "posted_at": "2026-01-01", "reason":
                              "training_label_uncertain"}) == "ready_for_llm"


def test_streaming_inventory_verifies_archive_and_samples(tmp_path: Path):
    archive = tmp_path / "archive"
    archive.mkdir()
    row = {"title": "UX designer", "description_text": "Design interfaces. " * 20,
           "reason": "classifier_score", "posted_at": "2026-01-01"}
    manifest = {"complete": True, "source_as_of": "2026-10-13", "consolidation": {
        "counts": {"retained": 2, "unresolved": 1}, "outputs": {}}}
    for name, rows in [("retained", [row, row]), ("unresolved", [{**row, "description_text": ""}])]:
        path = archive / f"{name}.jsonl.gz"
        with gzip.open(path, "wt") as stream:
            for record in rows:
                stream.write(json.dumps(record) + "\n")
        manifest["consolidation"]["outputs"][name] = {
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
    (archive / "status.json").write_text(json.dumps(manifest))
    output = tmp_path / "report"
    result = inventory(archive, output, sample_size=1)
    assert result["counts"]["retained"]["rows"] == 2
    assert result["counts"]["missing_description"]["rows"] == 1
    with gzip.open(output / "sample-retained.jsonl.gz", "rt") as stream:
        assert len(list(stream)) == 1
    manifest["consolidation"]["outputs"]["retained"]["sha256"] = "wrong"
    (archive / "status.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="content hash"):
        inventory(archive, output)
