import argparse
import gzip
import io
import json
from pathlib import Path
from unittest.mock import patch

import pytest

from skillgap.market.extraction_gpu import (
    ExtractionValidationError,
    Journal,
    digest,
    grounded,
    infer,
    merge,
    run,
)
from skillgap.market.extraction_plan import SCHEMA


def posting(key="one"):
    return {"posting_key": key, "title": "Cloud engineer", "description_text": "Use Python.",
            "posted_at": "2025-01-01", "posted_date_conflict": True}


def result():
    return {"is_tech": True, "eligibility_evidence": "Use Python.", "role": "Cloud engineer",
            "pathways": ["cloud_platform"],
            "languages": [{"text": "Python", "requirement": "mentioned"}],
            "tools": [], "skills": [], "libraries_frameworks": [], "certifications": []}


def test_grounding_and_nontech_contradictions():
    grounded(result(), posting(), SCHEMA)
    value = result()
    value["languages"][0]["text"] = "Rust"
    repairs = grounded(value, posting(), SCHEMA)
    assert value["languages"] == []
    assert repairs == [{"action": "drop_unsupported", "field": "languages",
                        "original_text": "Rust"}]
    value = result()
    value["is_tech"] = False
    with pytest.raises(ValueError, match="Nontech"):
        grounded(value, posting(), SCHEMA)


def test_grounding_repairs_typography_and_duplicates():
    value = result()
    value["eligibility_evidence"] = "You’ll use Python."
    value["tools"] = [{"text": "Python", "requirement": "mentioned"}]
    row = {**posting(), "description_text": "You'll use Python."}
    repairs = grounded(value, row, SCHEMA)
    assert value["eligibility_evidence"] == "You'll use Python."
    assert value["tools"] == []
    assert {repair["action"] for repair in repairs} == {
        "restore_source_quote", "drop_duplicate",
    }

    value = result()
    value["eligibility_evidence"] = "Absent evidence"
    with pytest.raises(ExtractionValidationError) as error:
        grounded(value, posting(), SCHEMA)
    assert error.value.code == "eligibility_evidence_not_in_source"


def test_failed_response_keeps_bounded_model_excerpt():
    value = result()
    value["eligibility_evidence"] = "Absent evidence"
    content = json.dumps(value)
    body = {"choices": [{"finish_reason": "stop", "message": {"content": content}}]}
    with patch("urllib.request.urlopen", return_value=io.BytesIO(json.dumps(body).encode())):
        record = infer("http://127.0.0.1:8000", posting(), 0, "prompt", SCHEMA, 100, "r", "m")
    assert record["error_code"] == "eligibility_evidence_not_in_source"
    assert record["model_output_excerpt"] == content
    assert record["model_output_chars"] == len(content)
    assert record["model_output_truncated"] is False
    assert "extraction" not in record


def test_successful_repair_is_recorded():
    value = result()
    value["languages"].append({"text": "Rust", "requirement": "mentioned"})
    content = json.dumps(value)
    body = {"choices": [{"finish_reason": "stop", "message": {"content": content}}]}
    with patch("urllib.request.urlopen", return_value=io.BytesIO(json.dumps(body).encode())):
        record = infer("http://127.0.0.1:8000", posting(), 0, "prompt", SCHEMA, 100, "r", "m")
    assert record["status"] == "ok"
    assert record["extraction"]["languages"] == result()["languages"]
    assert record["repairs"] == [{"action": "drop_unsupported", "field": "languages",
                                  "original_text": "Rust"}]
    assert record["model_output_sha256"]


def test_output_limit_is_not_a_success():
    body = {"choices": [{"finish_reason": "length", "message": {"content": "{}"}}]}
    with patch("urllib.request.urlopen", return_value=io.BytesIO(json.dumps(body).encode())):
        record = infer("http://127.0.0.1:8000", posting(), 0, "prompt", SCHEMA, 100, "r", "m")
    assert record["status"] == "output_limit"
    assert record["error_code"] == "output_limit"
    assert record["model_output_excerpt"] == "{}"
    assert "extraction" not in record
    assert record["source"]["posted_date_conflict"] is True


def test_vllm_empty_health_and_structured_response(tmp_path):
    args = arguments(tmp_path)
    manifest_path = tmp_path / "package.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["engine"] = "vllm"
    manifest_path.write_text(json.dumps(manifest))

    def fake_open(request, **_kwargs):
        if isinstance(request, str):
            return io.BytesIO(b"")
        payload = json.loads(request.data)
        assert payload["response_format"]["type"] == "json_schema"
        assert payload["response_format"]["json_schema"]["schema"] == SCHEMA
        assert payload["chat_template_kwargs"]["enable_thinking"] is False
        return io.BytesIO(json.dumps({"choices": [{"finish_reason": "stop",
                         "message": {"content": json.dumps(result())}}]}).encode())

    with patch("urllib.request.urlopen", side_effect=fake_open), patch("signal.signal"):
        run(args)
    journal = Journal(args.output)
    assert list(journal.statuses.values()) == ["ok", "ok"]
    journal.close()


def test_partial_journal_tail_and_duplicate_merge(tmp_path):
    journal = Journal(tmp_path)
    row = {"key": "one", "status": "ok", "extraction": result()}
    journal.append(row)
    journal.stream.close()
    with (tmp_path / "current.jsonl").open("ab") as stream:
        stream.write(b'{"partial":')
    resumed = Journal(tmp_path)
    assert resumed.statuses == {"one": "ok"}
    resumed.append(row)
    resumed.append({"key": "two", "status": "failed"})
    resumed.close()
    destination = tmp_path / "merged.jsonl.gz"
    merge(tmp_path, destination)
    with gzip.open(destination, "rt") as stream:
        assert len(list(stream)) == 1
    with pytest.raises(ValueError, match="exists"):
        merge(tmp_path, destination)


def arguments(tmp_path: Path):
    source = tmp_path / "input.gz"
    with gzip.open(source, "wt") as stream:
        for key in ("one", "two", "three"):
            stream.write(json.dumps(posting(key)) + "\n")
    package = {"input_sha256": digest(source), "input_rows": 3,
               "model": {"sha256": "synthetic"}, "engine_revision": "synthetic"}
    (tmp_path / "package.json").write_text(json.dumps(package))
    (tmp_path / "system-prompt.txt").write_text("Synthetic prompt")
    (tmp_path / "job-extraction.schema.json").write_text(json.dumps(SCHEMA))
    return argparse.Namespace(input=source, package=tmp_path, output=tmp_path / "output",
                              endpoints=["http://127.0.0.1:8000", "http://127.0.0.1:8001"],
                              concurrency=1, limit=2, max_tokens=100, max_hours=1,
                              hourly_rate=0.378, retry_failures=False)


def test_full_round_trip_resume_and_changed_prompt(tmp_path):
    args = arguments(tmp_path)
    requests = []
    def fake_open(request, **_kwargs):
        if isinstance(request, str):
            return io.BytesIO(b'{"status":"ok"}')
        payload = json.loads(request.data)
        assert payload["chat_template_kwargs"]["enable_thinking"] is False
        assert payload["response_format"]["schema"] == SCHEMA
        requests.append(request.full_url)
        return io.BytesIO(json.dumps({"choices": [{"finish_reason": "stop",
                         "message": {"content": json.dumps(result())}}]}).encode())
    with patch("urllib.request.urlopen", side_effect=fake_open), patch("signal.signal"):
        run(args)
        assert len(requests) == 2
        assert len(set(requests)) == 2
        args.limit = 0
        run(args)
        assert len(requests) == 3  # Successful first-run records were reused.
        progress = json.loads((args.output / "progress.json").read_text())
        assert progress["all_rows_successful"] is True
        (tmp_path / "system-prompt.txt").write_text("Changed prompt")
        with pytest.raises(ValueError, match="changed"):
            run(args)


def test_stop_file_and_input_checksum(tmp_path):
    args = arguments(tmp_path)
    (tmp_path / "STOP").touch()
    with patch("urllib.request.urlopen", side_effect=lambda *a, **k: io.BytesIO(
            b'{"status":"ok"}')), patch("signal.signal"):
        run(args)
    progress = json.loads((args.output / "progress.json").read_text())
    assert progress["session_completed"] == 0
    args.input.write_bytes(b"changed")
    with pytest.raises(ValueError, match="checksum"):
        run(args)
