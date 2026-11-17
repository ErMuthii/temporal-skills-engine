"""Synthetic raw-source sampling, resumable labels, and saved first-filter inference."""

import json
from pathlib import Path

import pytest

from skillgap.annotation.groq_benchmark import GroqHTTPFailure
from skillgap.ingestion.manifest import sha256_file
from skillgap.market.corpus import digest_json
from skillgap.market.eligibility_training import (
    SCOPE,
    _jsonl,
    label_sample,
    prepare_text,
    read_sample,
    sample_raw,
    score_records,
    train_classifier,
)


def training_sample(tmp_path: Path, count: int = 24) -> Path:
    folder = tmp_path / "sample"
    folder.mkdir()
    rows = []
    for index in range(count):
        tech = index % 2 == 0
        title = "Cloud DevOps Engineer C++ C# .NET" if tech else "Food Safety Inspector"
        text = (
            "Design software infrastructure and automate cloud deployments with Python."
            if tech
            else "Inspect poultry processing lines and enforce food hygiene standards."
        )
        text += f" Synthetic record {index}."
        rows.append(
            {
                "posting_key": str(index),
                "title": title,
                "description_text": text,
                "input_sha256": digest_json([title, text]),
            }
        )
    path = folder / "sample.jsonl"
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))
    (folder / "manifest.json").write_text(
        json.dumps({"selected": count, "sample_sha256": sha256_file(path)})
    )
    return folder


def fake_groq(payload: dict, _key: str) -> dict:
    rows = json.loads(payload["messages"][1]["content"])
    items = [
        {
            "posting_key": row["posting_key"],
            "label": "tech" if "Engineer" in row["title"] else "nontech",
            "category": "cloud_devops" if "Engineer" in row["title"] else "food_inspection",
            "reason": "Primary responsibilities determine the category.",
        }
        for row in reversed(rows)
    ]
    return {
        "id": "synthetic",
        "usage": {"total_tokens": 100},
        "choices": [
            {"finish_reason": "stop", "message": {"content": json.dumps({"items": items})}}
        ],
    }


def test_preparation_keeps_responsibilities_and_valid_json_unicode(tmp_path):
    text = "Company introduction. " * 50 + "\nResponsibilities\nBuild digital interfaces."
    prepared = prepare_text(text)
    assert "Build digital interfaces" in prepared
    assert prepare_text(prepared) == prepared
    path = tmp_path / "unicode.jsonl"
    path.write_text(json.dumps({"text": "UX\u2028UI"}, ensure_ascii=False) + "\n")
    assert _jsonl(path) == [{"text": "UX\u2028UI"}]


def test_scope_is_broad_and_not_limited_to_programming():
    for phrase in (
        "Cloud",
        "DevOps",
        "SRE",
        "UX/UI",
        "Coding is NOT required",
        "Embedded",
        "semiconductor",
        "IT support",
        "not exhaustive",
    ):
        assert phrase in SCOPE


def test_raw_sampling_includes_titles_rejected_by_old_rules_and_excludes_protected(tmp_path):
    pa = pytest.importorskip("pyarrow")
    pq = pytest.importorskip("pyarrow.parquet")
    entries = []
    for index, kind in enumerate(("active", "changes", "closed")):
        path = tmp_path / "raw" / "synthetic" / f"{kind}.parquet"
        path.parent.mkdir(parents=True, exist_ok=True)
        rows = [
            {
                "id": f"synthetic:{index}-{i}",
                "company_id": f"company-{index}-{i}",
                "title": title,
                "posted_at": "2025-02-03T00:00:00Z",
                "description_plain": (
                    f"Synthetic {index}-{i}. " + "Primary duties concern the advertised role. " * 8
                ),
                "apply_url": "https://example.com/job",
            }
            for i, title in enumerate(("UX Designer", "Food Inspector", "Cloud Engineer"))
        ]
        pq.write_table(pa.Table.from_pylist(rows), path)
        entries.append(
            {
                "path": path.name,
                "kind": kind,
                "partition_date": None,
                "sha256": sha256_file(path),
                "bytes": path.stat().st_size,
            }
        )
    plan = {
        "files": entries,
        "repository": "synthetic",
        "revision": "synthetic",
        "active_as_of": "2026-10-13T00:00:00+00:00",
        "plan_id": "synthetic-plan",
    }
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps(plan))
    protected = tmp_path / "protected"
    protected.mkdir()
    key = digest_json(["synthetic", "synthetic:0-0"])
    (protected / "sample.jsonl").write_text(json.dumps({"posting_key": key}) + "\n")
    folder = sample_raw(
        tmp_path,
        plan_path,
        tmp_path / "out",
        count=8,
        max_files=3,
        max_bytes=1_000_000,
        protected_roots=[protected],
    )
    rows = read_sample(folder)
    assert len(rows) == 8 and key not in {row["posting_key"] for row in rows}
    assert {row["source_kind"] for row in rows} == {"active", "changes", "closed"}
    assert {"UX Designer", "Food Inspector", "Cloud Engineer"} <= {r["title"] for r in rows}
    assert (
        sample_raw(
            tmp_path,
            plan_path,
            tmp_path / "out",
            count=8,
            max_files=3,
            max_bytes=1_000_000,
            protected_roots=[protected],
        )
        == folder
    )


def test_label_resume_does_not_repeat_requests_and_preserves_reversed_response_ids(tmp_path):
    folder = training_sample(tmp_path)
    first = label_sample(folder, api_key="synthetic", request_fn=fake_groq, interval=0)
    assert first["counts"] == {"tech": 12, "nontech": 12}

    def forbidden(*_):
        raise AssertionError("A resumed complete run must not send another request")

    again = label_sample(folder, api_key="synthetic", request_fn=forbidden, interval=0)
    assert again["labelled"] == 24 and again["tokens_this_session"] == 0
    assert again["tokens_all_sessions"] == first["tokens_all_sessions"]


def test_quota_stops_cleanly_and_budget_can_stop_before_any_request(tmp_path):
    folder = training_sample(tmp_path)

    def limited(*_):
        raise GroqHTTPFailure(429, 3600)

    summary = label_sample(folder, api_key="synthetic", request_fn=limited)
    assert summary["stopped"] == "groq_http_429" and summary["pending"] == 24
    summary = label_sample(folder, api_key="synthetic", request_fn=limited, token_budget=1)
    assert summary["stopped"] == "session_token_budget"


def test_label_response_cannot_change_sample_membership(tmp_path):
    folder = training_sample(tmp_path)

    def wrong(payload, key):
        result = fake_groq(payload, key)
        result["choices"][0]["message"]["content"] = json.dumps(
            {
                "items": [
                    {
                        "posting_key": "other",
                        "label": "tech",
                        "category": "cloud",
                        "reason": "software",
                    }
                ]
            }
        )
        return result

    result = label_sample(folder, api_key="synthetic", request_fn=wrong)
    assert result["stopped"] == "invalid_response_membership"
    assert result["labelled"] == 0 and result["pending"] == 24
    assert result["tokens_this_session"] == 100
    assert not list(Path(result["labels_dir"]).glob("batch-*.json"))
    resumed = label_sample(folder, api_key="synthetic", request_fn=fake_groq, interval=0)
    assert resumed["labelled"] == 24
    assert resumed["tokens_all_sessions"] == 300  # Includes the discarded response.


def test_training_and_inference_roundtrip_with_text_hash_checks(tmp_path):
    import joblib

    folder = training_sample(tmp_path)
    labelled = label_sample(folder, api_key="synthetic", request_fn=fake_groq, interval=0)
    labels_dir = Path(labelled["labels_dir"])
    trained = train_classifier(folder, labels_dir, tmp_path / "models")
    bundle = joblib.load(Path(trained["model_dir"]) / "model.joblib")
    rows = read_sample(folder)
    scores = score_records(bundle, rows)
    assert trained["tech"] == trained["nontech"] == 12
    assert scores[0] > scores[1]
    assert {"c++", "c#", ".net"} <= set(bundle["parts"]["title_words"].vocabulary_)
    checkpoint = next(labels_dir.glob("batch-*.json"))
    content = json.loads(checkpoint.read_text())
    content["labels"][0]["input_sha256"] = "changed"
    checkpoint.write_text(json.dumps(content))
    with pytest.raises(ValueError, match="hash differs"):
        train_classifier(folder, labels_dir, tmp_path / "models")
