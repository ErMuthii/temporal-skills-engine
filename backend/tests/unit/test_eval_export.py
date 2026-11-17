"""Frozen held-out export input validation without a database dependency."""

import hashlib
import json

import pytest

from skillgap.market.eval_export import load_sample


def test_load_sample_rejects_tampering_and_duplicate_keys(tmp_path):
    directory = tmp_path / "sample"
    directory.mkdir()
    keys = ["a" * 64, "b" * 64]
    rows = [{"posting_key": key, "description_text": "Python"} for key in keys]
    content = "".join(json.dumps(row) + "\n" for row in rows)
    (directory / "sample.jsonl").write_text(content)
    manifest = {
        "corpus_id": "c" * 64,
        "sample_id": "d" * 64,
        "sample_count": 2,
        "sample_sha256": hashlib.sha256(content.encode()).hexdigest(),
        "heldout_posting_keys": keys,
    }
    (directory / "manifest.json").write_text(json.dumps(manifest))
    assert load_sample(directory)[1] == rows
    manifest["heldout_posting_keys"] = [keys[0], keys[0]]
    (directory / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="posting keys differ"):
        load_sample(directory)
    manifest["heldout_posting_keys"] = keys
    (directory / "manifest.json").write_text(json.dumps(manifest))
    (directory / "sample.jsonl").write_text(content + "\n")
    with pytest.raises(ValueError, match="checksum mismatch"):
        load_sample(directory)
