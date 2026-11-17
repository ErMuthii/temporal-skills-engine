"""Synthetic candidate discovery never scans or reveals the held-out posting."""

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from skillgap.ingestion.manifest import sha256_file
from skillgap.market.candidate_discovery import LiteralMatcher, discover_candidates
from skillgap.market.corpus import PostingRecord, digest_json
from skillgap.market.onet_vocab import ONET_SHA256


def _fixtures(root: Path) -> tuple[Path, Path, Path]:
    corpus = root / "corpus"
    corpus.mkdir()
    records = []
    for index, description in enumerate((
        "Groovy and TeamCity are required. " * 8,
        "Groovy and Spock are required. " * 8,
        "TeamCity is required. " * 10,
    )):
        record = PostingRecord(
            posting_key=digest_json(["candidate-test", index]),
            source="openjobdata",
            source_job_id=f"job-{index}",
            source_url=f"https://example.test/jobs/{index}",
            title="Software Engineer",
            company="Example",
            description_text=description,
            text_sha256=hashlib.sha256(description.encode()).hexdigest(),
            row_sha256=digest_json(["row", index]),
            posted_at=datetime(2026, 6, 1, tzinfo=UTC),
            observed_at=None,
            country="Kenya",
            role_family="software_engineering",
        )
        records.append(record)
    posting_path = corpus / "postings.jsonl"
    posting_path.write_text("".join(record.model_dump_json() + "\n" for record in records))
    identity = {
        "postings_sha256": sha256_file(posting_path),
        "parameters": {"start": "2026-06-01", "end_exclusive": "2026-07-01"},
        "archive_sha256": "0" * 64,
    }
    (corpus / "manifest.json").write_text(json.dumps({
        **identity,
        "corpus_id": digest_json(identity),
        "posting_count": len(records),
        "source_complete": True,
    }))
    stage = root / "stage"
    stage.mkdir()
    candidates = [
        {"candidate_id": f"candidate:{term}", "example": term, "status": "pending_review",
         "hot_technology": False, "in_demand_for_any_occupation": False,
         "occupations": [], "elements": []}
        for term in ("Groovy", "TeamCity", "Spock")
    ]
    (stage / "candidates.jsonl").write_text(
        "".join(json.dumps(row) + "\n" for row in candidates)
    )
    (stage / "manifest.json").write_text(json.dumps({
        "stage_version": "onet-software-candidates/v1",
        "source_sha256": ONET_SHA256,
        "distinct_examples": len(candidates),
    }))
    holdout = root / "holdout"
    holdout.mkdir()
    (holdout / "sample.jsonl").write_text(json.dumps({
        "posting_key": records[1].posting_key,
        "description_text": records[1].description_text,
    }) + "\n")
    (holdout / "manifest.json").write_text(json.dumps({
        "sample_id": "synthetic-holdout",
        "corpus_id": digest_json(identity),
        "sample_count": 1,
        "sample_sha256": sha256_file(holdout / "sample.jsonl"),
        "heldout_posting_keys": [records[1].posting_key],
    }))
    return corpus, stage, holdout


def test_literal_matcher_respects_token_boundaries() -> None:
    matcher = LiteralMatcher(["Groovy", "TeamCity"])
    text = "Groovy, not Groovyish; teamcity and TeamCity."
    found = matcher.find(text)
    assert set(found) == {0, 1}
    assert text[slice(*found[0])] == "Groovy"
    assert text[slice(*found[1])] == "teamcity"


def test_discovery_excludes_holdout_and_counts_unique_postings(tmp_path: Path) -> None:
    corpus, stage, holdout = _fixtures(tmp_path)
    output = discover_candidates(corpus, stage, holdout, tmp_path / "results")
    rows = [json.loads(line) for line in (output / "ranked.jsonl").read_text().splitlines()]
    by_name = {row["example"]: row for row in rows}
    assert by_name["Groovy"]["unique_postings"] == 1
    assert by_name["TeamCity"]["unique_postings"] == 2
    assert by_name["Spock"]["unique_postings"] == 0
    assert by_name["Spock"]["evidence"] == []
    assert json.loads((output / "manifest.json").read_text())["excluded_test_postings"] == 1
    assert discover_candidates(corpus, stage, holdout, tmp_path / "results") == output


def test_discovery_rejects_corrupt_holdout(tmp_path: Path) -> None:
    corpus, stage, holdout = _fixtures(tmp_path)
    (holdout / "sample.jsonl").write_text("{}\n")
    with pytest.raises(ValueError, match="Test sample"):
        discover_candidates(corpus, stage, holdout, tmp_path / "results")
