"""Synthetic title-eligibility pilot tests; no private job text or model download."""

import hashlib
import json

import pytest

from skillgap.market.role_matcher import (
    PROTOTYPES,
    evaluate_review,
    score_frozen_corpus_preview,
    score_sample,
)


class FakeEncoder:
    def encode(self, titles):
        negatives = {item.title for item in PROTOTYPES if item.family is None}
        vectors = {
            "Backend Software Developer": [1.0, 0.0],
            "Food Quality Technician": [0.0, 1.0],
            "Unknown QA Role": [1.0, 1.0],
        }
        return [vectors.get(title, [0.0, 1.0] if title in negatives else [1.0, 0.0])
                for title in titles]


def _sample(tmp_path):
    sample_dir = tmp_path / "sample"
    sample_dir.mkdir()
    rows = [
        {"posting_key": "a", "stratum": "accepted", "title": "Backend Software Developer",
         "source_row_sha256": "sha-a"},
        {"posting_key": "b", "stratum": "rejected_tech_hint",
         "title": "Food Quality Technician", "source_row_sha256": "sha-b"},
        {"posting_key": "c", "stratum": "rejected_random",
         "title": "Unknown QA Role", "source_row_sha256": "sha-c"},
    ]
    sample_text = "".join(json.dumps(row) + "\n" for row in rows)
    (sample_dir / "sample.jsonl").write_text(sample_text)
    (sample_dir / "manifest.json").write_text(json.dumps({
        "version": "openjob-title-eligibility-review/v1",
        "sample_id": "synthetic-sample",
        "source_complete": True,
        "sample_count": len(rows),
        "sample_sha256": hashlib.sha256(sample_text.encode()).hexdigest(),
    }))
    return sample_dir


def test_score_and_review_require_frozen_source_and_complete_labels(tmp_path):
    sample_dir = _sample(tmp_path)
    predictions, summary = score_sample(sample_dir, FakeEncoder())
    assert summary["sample_count"] == 3
    assert [row["decision"] for row in predictions] == ["accept", "reject", "review"]
    assert "Development-sample" in summary["warning"]
    prediction_file = tmp_path / "predictions.jsonl"
    prediction_file.write_text("".join(json.dumps(row) + "\n" for row in predictions))
    review_file = tmp_path / "reviews.jsonl"
    review_file.write_text("".join(json.dumps(row) + "\n" for row in (
        {"posting_key": "a", "technical_role": True},
        {"posting_key": "b", "technical_role": False},
        {"posting_key": "c", "technical_role": False},
    )))
    report = evaluate_review(sample_dir, prediction_file, review_file)
    assert report["by_stratum"]["accepted"]["model_errors"] == 0
    assert report["by_stratum"]["rejected_random"]["model_reviews"] == 1
    assert "independent performance" in report["limitation"]

    review_file.write_text(review_file.read_text() + json.dumps({
        "posting_key": "a", "technical_role": True,
    }) + "\n")
    with pytest.raises(ValueError, match="complete sample"):
        evaluate_review(sample_dir, prediction_file, review_file)


def test_changed_sample_and_partial_inventory_are_refused(tmp_path):
    sample_dir = _sample(tmp_path)
    manifest_path = sample_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["source_complete"] = False
    manifest_path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="complete source inventory"):
        score_sample(sample_dir, FakeEncoder())
    manifest["source_complete"] = True
    manifest_path.write_text(json.dumps(manifest))
    (sample_dir / "sample.jsonl").write_text((sample_dir / "sample.jsonl").read_text() + "\n")
    with pytest.raises(ValueError, match="checksum mismatch"):
        score_sample(sample_dir, FakeEncoder())


def test_frozen_corpus_preview_is_bounded_and_provenance_checked(tmp_path):
    corpus_dir = tmp_path / "corpus"
    corpus_dir.mkdir()
    rows = [
        {"posting_key": "a", "title": "Backend Software Developer",
         "role_family": "software_engineering", "row_sha256": "row-a", "text_sha256": "text-a"},
        {"posting_key": "b", "title": "Food Quality Technician",
         "role_family": "quality_assurance", "row_sha256": "row-b", "text_sha256": "text-b"},
        {"posting_key": "c", "title": "Backend Software Developer",
         "role_family": "software_engineering", "row_sha256": "row-c", "text_sha256": "text-c"},
    ]
    text = "".join(json.dumps(row) + "\n" for row in rows)
    (corpus_dir / "postings.jsonl").write_text(text)
    (corpus_dir / "manifest.json").write_text(json.dumps({
        "corpus_id": "synthetic-corpus", "source_complete": True,
        "postings_sha256": hashlib.sha256(text.encode()).hexdigest(),
    }))
    predictions, report = score_frozen_corpus_preview(corpus_dir, FakeEncoder(), limit=3)
    assert report["unique_title_count"] == 2
    assert [row["decision"] for row in predictions] == ["accept", "reject", "accept"]
    assert predictions[1]["baseline_family"] == "quality_assurance"
    with pytest.raises(ValueError, match="1 to 1024"):
        score_frozen_corpus_preview(corpus_dir, FakeEncoder(), limit=0)
    (corpus_dir / "postings.jsonl").write_text(text + "\n")
    with pytest.raises(ValueError, match="checksum mismatch"):
        score_frozen_corpus_preview(corpus_dir, FakeEncoder(), limit=3)
