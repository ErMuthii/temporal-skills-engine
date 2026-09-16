from __future__ import annotations

import json
from pathlib import Path

from skillgap.ingestion.cli import extract_mailbox, inspect_mailbox
from skillgap.ingestion.email import extract_staged_alert, iter_headers, iter_messages

SAMPLE_MBOX = b"""From sender@example.org Thu Jan 29 13:12:42 +0000 2026
From: Jobs Team <alerts@example.org>
To: Student <student@university.test>
Date: Thu, 29 Jan 2026 13:12:42 +0000
Message-ID: <message-1@example.org>
Subject: Weekly technology opportunities
MIME-Version: 1.0
Content-Type: text/plain; charset=utf-8

Backend Developer
Python and PostgreSQL required.
Contact recruiter@example.org, +254 712 345 678, +254 (0) 703-034000 or 0712345678.
From sender@example.org Fri Jan 30 08:00:00 +0000 2026
From: Careers <careers@example.net>
Date: Fri, 30 Jan 2026 08:00:00 +0000
Message-ID: <message-2@example.net>
Subject: New data roles
MIME-Version: 1.0
Content-Type: text/html; charset=utf-8

<html><body><h1>Data Analyst</h1><p>SQL and Power BI</p>
<a href="https://jobs.example.net/42?utm_source=email&contact=jobs@example.net">View job</a>
<a href="https://jobs.example.net/call/0712345678">Private contact link</a></body></html>
"""


def write_sample_mbox(directory: Path) -> Path:
    path = directory / "sample.mbox"
    path.write_bytes(SAMPLE_MBOX)
    return path


def test_header_reader_is_streaming_and_counts_messages(tmp_path: Path) -> None:
    headers = list(iter_headers(write_sample_mbox(tmp_path)))

    assert len(headers) == 2
    assert str(headers[0][1]["Subject"]) == "Weekly technology opportunities"


def test_inspection_hides_subjects_by_default(tmp_path: Path) -> None:
    result = inspect_mailbox(write_sample_mbox(tmp_path))

    assert result["message_count"] == 2
    assert result["years"] == {"2026": 2}
    assert "top_subjects" not in result


def test_extracts_content_without_personal_contacts(tmp_path: Path) -> None:
    records = [extract_staged_alert(raw) for raw in iter_messages(write_sample_mbox(tmp_path))]

    assert len(records) == 2
    assert "Python and PostgreSQL" in records[0].text
    assert "student@university.test" not in json.dumps(records[0].to_dict())
    assert "recruiter@example.org" not in records[0].text
    assert "+254 712 345 678" not in records[0].text
    assert "+254 (0) 703-034000" not in records[0].text
    assert "0712345678" not in records[0].text
    assert "[email redacted]" in records[0].text
    assert "[phone redacted]" in records[0].text
    assert records[1].links == ["https://jobs.example.net/42"]
    assert "SQL and Power BI" in records[1].text


def test_message_keys_are_stable(tmp_path: Path) -> None:
    path = write_sample_mbox(tmp_path)

    first = [extract_staged_alert(raw) for raw in iter_messages(path)]
    second = [extract_staged_alert(raw) for raw in iter_messages(path)]

    assert [item.message_key for item in first] == [item.message_key for item in second]


def test_extract_writes_jsonl_and_provenance_manifest(tmp_path: Path) -> None:
    input_path = write_sample_mbox(tmp_path)
    output_path = tmp_path / "staging" / "alerts.jsonl"

    result = extract_mailbox(input_path, output_path)

    records = [json.loads(line) for line in output_path.read_text().splitlines()]
    manifest_path = Path(str(result["manifest"]))
    manifest = json.loads(manifest_path.read_text())
    assert len(records) == 2
    assert records[0]["source_message_index"] == 1
    assert manifest["source_file"] == "sample.mbox"
    assert manifest["source_sha256"]
    assert manifest["output_sha256"]
    assert manifest["record_counts"]["records_written"] == 2
    assert "student@university.test" not in output_path.read_text()


def test_message_size_limit_is_recorded_as_warning(tmp_path: Path) -> None:
    path = write_sample_mbox(tmp_path)

    records = list(iter_messages(path, limit=1, max_message_bytes=150))
    staged = extract_staged_alert(records[0])

    assert records[0].truncated
    assert "message_exceeded_size_limit" in staged.warnings
