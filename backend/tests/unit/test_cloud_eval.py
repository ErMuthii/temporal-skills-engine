"""Independent review samples use synthetic descriptions and human-style gold labels."""

import gzip
import hashlib
import json
from datetime import UTC, datetime

import pytest

from skillgap.annotation.taxonomy import VOCABULARY
from skillgap.ingestion.manifest import sha256_file
from skillgap.market.cloud_eval import create_review_sample, evaluate_review
from skillgap.market.corpus import PostingRecord, digest_json


def corpus_fixture(tmp_path, count=12):
    path = tmp_path / "corpus"
    path.mkdir()
    records = []
    evidence = []
    for index in range(count):
        description = "Python and ReactJS are required. " * 8
        key = digest_json(["synthetic-posting", index])
        record = PostingRecord(
            posting_key=key,
            source="openjobdata",
            source_job_id=f"synthetic:{index}",
            source_url=f"https://example.com/jobs/{index}",
            title="Software Engineer",
            company="",
            description_text=description,
            text_sha256=hashlib.sha256(description.encode()).hexdigest(),
            row_sha256=digest_json(["synthetic-row", index]),
            posted_at=datetime(2026, 6 + index % 2, 1, tzinfo=UTC),
            observed_at=None,
            country="United States",
            role_family="software_engineering" if index < 6 else "data_ai",
        )
        records.append(record.model_dump_json() + "\n")
        evidence.append({
            "posting_key": key,
            "extraction": {"mentions": [
                {"start_char": 0, "end_char": 6, "surface": "Python",
                 "skill_id": "skill:python"}
            ] if index % 2 == 0 else []},
        })
    (path / "postings.jsonl").write_text("".join(records))
    with gzip.open(path / "extractions.jsonl.gz", "wt", encoding="utf-8") as output:
        for row in evidence:
            output.write(json.dumps(row) + "\n")
    manifest = {
        "corpus_id": digest_json(["synthetic-corpus"]),
        "parameters": {"source": "openjobdata"},
        "posting_count": count,
        "source_complete": False,
        "postings_sha256": sha256_file(path / "postings.jsonl"),
        "extractions_sha256": sha256_file(path / "extractions.jsonl.gz"),
    }
    (path / "manifest.json").write_text(json.dumps(manifest))
    return path


def test_review_sample_is_deterministic_and_scores_human_spans(tmp_path):
    corpus = corpus_fixture(tmp_path)
    first = create_review_sample(corpus, tmp_path / "evaluations", count=12)
    assert first == create_review_sample(corpus, tmp_path / "evaluations", count=12)
    assert first["source_complete"] is False
    sample_dir = tmp_path / "evaluations" / first["sample_id"]
    samples = [json.loads(line) for line in (sample_dir / "sample.jsonl").read_text().splitlines()]
    assert len(samples) == 12
    assert first["zero_prediction_examples"] == 6
    template = sample_dir / "review-template.jsonl"
    with pytest.raises(ValueError, match="Unreviewed"):
        evaluate_review(sample_dir, template)
    reviews = []
    for row in samples:
        reviews.append({
            "posting_key": row["posting_key"],
            "technical_role": True,
            "gold_mentions": [
                {"start_char": 0, "end_char": 6, "skill_id": "skill:python"}
            ] if row["predictions"] else [],
        })
    review_file = tmp_path / "human-review.jsonl"
    review_file.write_text("".join(json.dumps(row) + "\n" for row in reviews))
    report = evaluate_review(sample_dir, review_file)
    assert report["exact_span_metrics"]["f1"] == 1
    assert report["normalized_span_metrics"]["f1"] == 1
    assert report["canonical_id_per_posting_metrics"]["f1"] == 1
    assert report["zero_prediction_postings"] == 6
    assert report["zero_prediction_with_gold"] == 0
    assert set(report["by_pathway"]) == {"software_engineering", "data_ai"}
    assert report["exact_span_metrics"]["recall_clustered_bootstrap_95"] == [1.0, 1.0]
    assert report["exact_span_metrics"]["recall_wilson_95"] is not None
    assert "Pilot-only" in report["interpretation"]

    changed = next(row for row in reviews if row["gold_mentions"])
    changed["gold_mentions"][0]["skill_id"] = "skill:react"
    review_file.write_text("".join(json.dumps(row) + "\n" for row in reviews))
    mismatch = evaluate_review(sample_dir, review_file)
    assert mismatch["exact_span_metrics"]["f1"] == 1
    assert mismatch["normalized_span_metrics"]["f1"] < 1


def test_review_rejects_bad_offsets_and_unknown_taxonomy_ids(tmp_path):
    corpus = corpus_fixture(tmp_path)
    sampled = create_review_sample(corpus, tmp_path / "evaluations", count=12)
    sample_dir = tmp_path / "evaluations" / sampled["sample_id"]
    template = [json.loads(line) for line in
                (sample_dir / "review-template.jsonl").read_text().splitlines()]
    for row in template:
        row["technical_role"] = True
        row["gold_mentions"] = []
    template[0]["gold_mentions"] = [
        {"start_char": 0, "end_char": 999999, "skill_id": "skill:invented"}
    ]
    review_file = tmp_path / "invalid-review.jsonl"
    review_file.write_text("".join(json.dumps(row) + "\n" for row in template))
    with pytest.raises(ValueError, match="Invalid or duplicate human gold span"):
        evaluate_review(sample_dir, review_file)


def test_review_jsonl_preserves_unicode_line_separator_inside_description(tmp_path):
    corpus = corpus_fixture(tmp_path)
    posting_path = corpus / "postings.jsonl"
    rows = [json.loads(line) for line in posting_path.read_text().split("\n") if line]
    rows[0]["description_text"] += "\u2028Additional context"
    rows[0]["text_sha256"] = hashlib.sha256(rows[0]["description_text"].encode()).hexdigest()
    posting_path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows))
    manifest_path = corpus / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["postings_sha256"] = sha256_file(posting_path)
    manifest_path.write_text(json.dumps(manifest))
    sampled = create_review_sample(corpus, tmp_path / "evaluations", count=12)
    sample_dir = tmp_path / "evaluations" / sampled["sample_id"]
    with (sample_dir / "review-template.jsonl").open(encoding="utf-8") as handle:
        reviews = [json.loads(line) for line in handle]
    for row in reviews:
        row.update(technical_role=False, gold_mentions=[])
    review_file = tmp_path / "unicode-review.jsonl"
    review_file.write_text("".join(json.dumps(row) + "\n" for row in reviews))
    assert evaluate_review(sample_dir, review_file)["false_eligible_postings"] == 12


def test_new_holdout_excludes_verified_development_sample(tmp_path):
    corpus = corpus_fixture(tmp_path, count=24)
    first = create_review_sample(corpus, tmp_path / "evaluations", count=12, seed="dev")
    development_dir = tmp_path / "evaluations" / first["sample_id"]
    holdout = create_review_sample(
        corpus,
        tmp_path / "evaluations",
        count=12,
        seed="untouched-test",
        exclude_sample_dir=development_dir,
    )
    test_dir = tmp_path / "evaluations" / holdout["sample_id"]
    dev_manifest = json.loads((development_dir / "manifest.json").read_text())
    test_manifest = json.loads((test_dir / "manifest.json").read_text())
    assert set(dev_manifest["heldout_posting_keys"]).isdisjoint(
        test_manifest["heldout_posting_keys"]
    )
    assert test_manifest["excluded_sample_id"] == first["sample_id"]
    assert test_manifest["excluded_posting_count"] == 12
    dev_manifest["corpus_id"] = "wrong-corpus"
    (development_dir / "manifest.json").write_text(json.dumps(dev_manifest))
    with pytest.raises(ValueError, match="not from this verified corpus"):
        create_review_sample(
            corpus,
            tmp_path / "another",
            count=12,
            exclude_sample_dir=development_dir,
        )


def test_evaluation_uses_exact_versioned_prediction_export(tmp_path):
    corpus = corpus_fixture(tmp_path)
    sampled = create_review_sample(corpus, tmp_path / "evaluations", count=12)
    sample_dir = tmp_path / "evaluations" / sampled["sample_id"]
    samples = [json.loads(line) for line in (sample_dir / "sample.jsonl").read_text().splitlines()]
    reviews = [{
        "posting_key": row["posting_key"],
        "technical_role": True,
        "gold_mentions": [{"start_char": 0, "end_char": 6, "skill_id": "skill:python"}],
    } for row in samples]
    review_file = tmp_path / "reviews.jsonl"
    review_file.write_text("".join(json.dumps(row) + "\n" for row in reviews))
    frozen_report = evaluate_review(sample_dir, review_file)
    assert frozen_report["exact_span_metrics"]["recall"] == 0.5
    batch_id = "e" * 64
    exported = [{
        "posting_key": row["posting_key"],
        "source_text_hash": hashlib.sha256(row["description_text"].encode()).hexdigest(),
        "batch_id": batch_id,
        "taxonomy_version": "local-skills/v4-test",
        "mentions": [{"start_char": 0, "end_char": 6, "surface": "Python",
                      "skill_id": "skill:python"}],
    } for row in samples]
    predictions_file = tmp_path / "predictions.jsonl"
    predictions_file.write_text("".join(json.dumps(row) + "\n" for row in exported))
    taxonomy_file = tmp_path / "taxonomy.json"
    taxonomy_file.write_text(VOCABULARY.model_copy(
        update={"version": "local-skills/v4-test"}
    ).model_dump_json())
    with pytest.raises(ValueError, match="Prediction taxonomy differs"):
        evaluate_review(sample_dir, review_file, predictions_file)
    updated = evaluate_review(sample_dir, review_file, predictions_file, taxonomy_file)
    assert updated["exact_span_metrics"]["recall"] == 1
    assert updated["prediction_source"] == "versioned_batch_export"
    assert updated["prediction_sha256"] == sha256_file(predictions_file)
    assert updated["prediction_batch_id"] == batch_id
    assert updated["taxonomy_version"] == "local-skills/v4-test"
    exported[0]["source_text_hash"] = "0" * 64
    predictions_file.write_text("".join(json.dumps(row) + "\n" for row in exported))
    with pytest.raises(ValueError, match="source text hash differs"):
        evaluate_review(sample_dir, review_file, predictions_file, taxonomy_file)
