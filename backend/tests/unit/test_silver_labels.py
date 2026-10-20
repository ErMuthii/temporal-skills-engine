"""Silver labelling is training-only, leak-proof, resumable and never invents offsets."""

import hashlib
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import anthropic
import httpx2
import pytest

from skillgap.ingestion.manifest import sha256_file
from skillgap.market.corpus import PostingRecord, digest_json
from skillgap.market.silver_labels import (
    MentionOut,
    locate_mentions,
    run_silver_labelling,
    stratum_quotas,
)

ROLES = ["software_engineering", "data_ai", "infrastructure"]


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _posting(index: int, text: str | None = None, title: str | None = None) -> PostingRecord:
    body = text or (
        f"Posting {index}. You will build services in Python and React Native, with C++ "
        "components and a React web client. We want Java experience, not JavaScript. "
        "Teams ship weekly and review each other's work carefully."
    )
    return PostingRecord(
        posting_key=_sha(f"key-{index}"),
        source="synthetic",
        source_job_id=str(index),
        source_url=f"https://example.invalid/{index}",
        title=title or f"Engineer {index}",
        company="Example Ltd",
        description_text=body,
        text_sha256=_sha(body),
        row_sha256=_sha(f"row-{index}"),
        posted_at=datetime(2026, 6 + index % 3, 5, tzinfo=UTC),
        observed_at=None,
        country=None,
        role_family=ROLES[index % 3],
    )


def _corpus(tmp_path: Path, postings: list[PostingRecord]) -> Path:
    directory = tmp_path / "corpus"
    directory.mkdir()
    lines = "".join(row.model_dump_json(exclude={"source_metadata"}) + "\n" for row in postings)
    (directory / "postings.jsonl").write_text(lines, encoding="utf-8")
    parameters = {"start": "2026-06-01", "end_exclusive": "2026-10-01"}
    identity = {
        "postings_sha256": sha256_file(directory / "postings.jsonl"),
        "parameters": parameters,
        "archive_sha256": "0" * 64,
    }
    (directory / "manifest.json").write_text(json.dumps({
        **identity, "corpus_id": digest_json(identity), "posting_count": len(postings),
    }))
    return directory


def _sample(tmp_path: Path, name: str, corpus: Path, postings: list[PostingRecord]) -> Path:
    directory = tmp_path / name
    directory.mkdir()
    # Real samples also carry hidden model predictions; the loader must never need them.
    rows = [{"posting_key": p.posting_key, "description_text": p.description_text,
             "predictions": [{"surface": "hidden"}]} for p in postings]
    (directory / "sample.jsonl").write_text(
        "".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8"
    )
    corpus_id = json.loads((corpus / "manifest.json").read_text())["corpus_id"]
    (directory / "manifest.json").write_text(json.dumps({
        "corpus_id": corpus_id, "sample_id": name,
        "sample_sha256": sha256_file(directory / "sample.jsonl"),
        "heldout_posting_keys": [p.posting_key for p in postings],
        "sample_count": len(postings),
    }))
    return directory


def _reply(role: str, mentions: list[tuple[str, str]]) -> SimpleNamespace:
    payload = {"role_category": role, "role_reason": "Synthetic reason.",
               "mentions": [{"surface": s, "category": c} for s, c in mentions]}
    return SimpleNamespace(
        stop_reason="end_turn", _request_id="req_synthetic",
        content=[SimpleNamespace(type="text", text=json.dumps(payload))],
        usage=SimpleNamespace(input_tokens=100, output_tokens=40,
                              cache_read_input_tokens=0, cache_creation_input_tokens=0),
    )


class FakeClaude:
    def __init__(self, fail_titles: set[str] | None = None) -> None:
        self.calls: list[dict[str, Any]] = []
        self.fail_titles = fail_titles or set()

    def __call__(self, **kwargs: Any) -> SimpleNamespace:
        self.calls.append(kwargs)
        message = kwargs["messages"][0]["content"]
        title = re.search(r"<title>(.*?)</title>", message).group(1)  # type: ignore[union-attr]
        if title in self.fail_titles:
            raise anthropic.APIConnectionError(
                request=httpx2.Request("POST", "https://example.invalid")
            )
        if title.startswith("Chef"):
            return _reply("not_digital_tech", [("Python", "programming_language")])
        if title.startswith("Embedded"):
            return _reply("borderline_scope", [])
        return _reply("software_engineering", [
            ("Python", "programming_language"), ("React Native", "framework_or_library"),
            ("React", "framework_or_library"), ("C", "programming_language"),
            ("Java", "programming_language"), ("Imaginary", "other_technical"),
        ])

    def titles(self) -> list[str]:
        return [re.search(r"<title>(.*?)</title>", c["messages"][0]["content"]).group(1)  # type: ignore[union-attr]
                for c in self.calls]


def test_quotas_sum_to_count_and_do_not_drown_small_strata():
    quotas = stratum_quotas({"big": 10_000, "mid": 1_000, "tiny": 4}, 100)
    assert sum(quotas.values()) == 100
    assert quotas["tiny"] >= 1  # proportional allocation would give it 0.04 of a posting
    assert quotas["big"] < 100 * 10_000 / 11_004  # square-root allocation, not proportional
    capped = stratum_quotas({"small": 2, "large": 1_000}, 50)
    assert capped == {"small": 2, "large": 48}
    with pytest.raises(ValueError, match="Only 3 eligible"):
        stratum_quotas({"a": 3}, 5)


def test_locate_mentions_uses_exact_whole_token_spans():
    text = "Use C and C++ with Java, not JavaScript. React Native beats React. Node.js too."
    mentions = [
        MentionOut(surface=s, category="other_technical")
        for s in ["C", "C++", "Java", "React", "React Native", "Node.js", "Missing"]
    ]
    located, unlocated = locate_mentions(text, mentions)
    spans = [(m["surface"], text[m["start_char"]:m["end_char"]]) for m in located]
    assert all(surface == sliced for surface, sliced in spans)
    surfaces = [m["surface"] for m in located]
    assert surfaces.count("C") == 1  # not the C of C++
    assert surfaces.count("C++") == 1
    assert surfaces.count("Java") == 1  # not inside JavaScript
    assert surfaces.count("React Native") == 1
    assert surfaces.count("React") == 1  # only the standalone one
    assert "Node.js" in surfaces
    assert unlocated == ["Missing"]


def test_locate_mentions_is_case_sensitive_and_flags_misquotes():
    text = "We go to market with rust-proof gear. Our R&D team uses PostgreSQL daily."
    mentions = [
        MentionOut(surface=surface, category="other_technical")
        for surface in ["Go", "Rust", "R", "PostgreSQL", "postgres", "x" * 80]
    ]
    located, unlocated = locate_mentions(text, mentions)
    assert [m["surface"] for m in located] == ["PostgreSQL"]
    assert unlocated == ["Go", "Rust", "R", "postgres", "x" * 60]


def test_refuses_to_run_without_excluding_an_evaluation_sample(tmp_path):
    corpus = _corpus(tmp_path, [_posting(i) for i in range(12)])
    with pytest.raises(ValueError, match="exclude-sample-dir"):
        run_silver_labelling(corpus, tmp_path / "out", [], count=5)


def test_rejects_excluded_sample_from_another_corpus(tmp_path):
    postings = [_posting(i) for i in range(12)]
    corpus = _corpus(tmp_path, postings)
    sample = _sample(tmp_path, "test-sample", corpus, postings[:2])
    manifest = json.loads((sample / "manifest.json").read_text())
    manifest["corpus_id"] = "f" * 64
    (sample / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="does not match this corpus"):
        run_silver_labelling(corpus, tmp_path / "out", [sample], count=5)


def test_dry_run_sends_nothing_and_excludes_by_key_and_by_text(tmp_path):
    postings = [_posting(i) for i in range(30)]
    duplicate_of_zero = _posting(30, text=postings[0].description_text)
    corpus = _corpus(tmp_path, [*postings, duplicate_of_zero])
    sample = _sample(tmp_path, "test-sample", corpus, postings[:4])
    fake = FakeClaude()
    summary = run_silver_labelling(
        corpus, tmp_path / "out", [sample], count=20, create_fn=fake
    )
    assert summary["sent"] is False and summary["postings"] == 20
    assert summary["purpose"] == "training_only"
    assert summary["excluded_evaluation_postings"] == 4
    assert summary["skipped_before_selection"]["excluded_evaluation_posting"] == 5
    assert fake.calls == []
    assert not (tmp_path / "out").exists()
    assert summary["rough_cost_usd_excluding_thinking"] is not None


def test_send_labels_postings_without_touching_evaluation_text(tmp_path):
    postings = [_posting(i) for i in range(24)]
    postings[5] = _posting(5, title="Chef de partie")
    postings[6] = _posting(6, title="Embedded firmware engineer")
    corpus = _corpus(tmp_path, postings)
    heldout = [postings[0], postings[1], postings[5]]
    sample = _sample(tmp_path, "test-sample", corpus, heldout)
    fake = FakeClaude()
    result = run_silver_labelling(
        corpus, tmp_path / "out", [sample], count=20, send=True, create_fn=fake, effort="low"
    )
    assert result["completed"] is True and result["labelled"] == 20
    sent_titles = set(fake.titles())
    assert not sent_titles & {"Engineer 0", "Engineer 1", "Chef de partie"}
    for call in fake.calls:
        assert "temperature" not in call and call["output_config"]["effort"] == "low"
        assert call["output_config"]["format"]["type"] == "json_schema"

    run_dir = tmp_path / "out" / result["plan_id"]
    rows = [json.loads(line) for line in (run_dir / "labels.jsonl").read_text().splitlines()]
    by_title = {row["title"]: row for row in rows}
    assert by_title["Embedded firmware engineer"]["technical_role"] is None
    software = by_title["Engineer 2"]
    assert software["technical_role"] is True
    assert software["role_category"] == "software_engineering"
    text = next(p for p in postings if p.title == "Engineer 2").description_text
    assert all(text[m["start_char"]:m["end_char"]] == m["surface"] for m in software["mentions"])
    assert {m["surface"] for m in software["mentions"]} == {
        "Python", "React Native", "React", "Java"
    }
    # The text says "C++", so a bare "C" must not be invented from it.
    assert software["unlocated_surfaces"] == ["C", "Imaginary"]

    manifest = json.loads((run_dir / "manifest.json").read_text())
    assert manifest["completed"] is True and manifest["purpose"] == "training_only"
    assert manifest["usage"]["input_tokens"] == 100 * 20
    assert manifest["excluded_sample_ids"] == ["test-sample"]
    assert "Never score a model" in " ".join(manifest["limitations"])
    assert "description_text" not in (run_dir / "labels.jsonl").read_text()


def test_not_digital_roles_carry_no_mentions(tmp_path):
    postings = [_posting(i) for i in range(10)]
    postings[3] = _posting(3, title="Chef de partie")
    corpus = _corpus(tmp_path, postings)
    sample = _sample(tmp_path, "test-sample", corpus, [postings[0]])
    result = run_silver_labelling(
        corpus, tmp_path / "out", [sample], count=9, send=True, create_fn=FakeClaude()
    )
    run_dir = tmp_path / "out" / result["plan_id"]
    rows = [json.loads(line) for line in (run_dir / "labels.jsonl").read_text().splitlines()]
    chef = next(row for row in rows if row["title"] == "Chef de partie")
    assert chef["technical_role"] is False and chef["mentions"] == []


def test_failures_are_recorded_and_resume_labels_only_the_rest(tmp_path):
    postings = [_posting(i) for i in range(14)]
    corpus = _corpus(tmp_path, postings)
    sample = _sample(tmp_path, "test-sample", corpus, [postings[0]])
    flaky = FakeClaude(fail_titles={"Engineer 3", "Engineer 4"})
    first = run_silver_labelling(  # 13 eligible after the exclusion: the failing titles are in
        corpus, tmp_path / "out", [sample], count=13, send=True, create_fn=flaky, workers=1
    )
    assert first["completed"] is False and first["labelled"] == 11
    assert first["failed_this_session"] == {"api_error": 2}
    run_dir = tmp_path / "out" / first["plan_id"]
    failed = [json.loads(line) for line in (run_dir / "failures.jsonl").read_text().splitlines()]
    assert {row["kind"] for row in failed} == {"api_error"}
    assert not (run_dir / "manifest.json").exists()

    healthy = FakeClaude()
    second = run_silver_labelling(
        corpus, tmp_path / "out", [sample], count=13, send=True, create_fn=healthy, workers=1
    )
    assert second["completed"] is True and second["labelled"] == 13
    assert sorted(healthy.titles()) == ["Engineer 3", "Engineer 4"]
    again = run_silver_labelling(
        corpus, tmp_path / "out", [sample], count=13, send=True, create_fn=healthy
    )
    assert again["note"] == "Run already complete" and len(healthy.calls) == 2


def test_refusal_and_invalid_output_are_failures_not_zero_skill_labels(tmp_path):
    postings = [_posting(i) for i in range(14)]
    corpus = _corpus(tmp_path, postings)
    sample = _sample(tmp_path, "test-sample", corpus, [postings[0]])

    def odd(**kwargs: Any) -> SimpleNamespace:
        title = re.search(r"<title>(.*?)</title>", kwargs["messages"][0]["content"]).group(1)  # type: ignore[union-attr]
        if title == "Engineer 2":
            return SimpleNamespace(stop_reason="refusal", content=[], usage=None,
                                   _request_id="req_refused")
        if title == "Engineer 3":
            reply = _reply("software_engineering", [])
            reply.content[0].text = "not json"
            return reply
        return FakeClaude()(**kwargs)

    result = run_silver_labelling(
        corpus, tmp_path / "out", [sample], count=13, send=True, create_fn=odd, workers=1
    )
    assert result["completed"] is False and result["labelled"] == 11
    assert result["failed_this_session"] == {"refusal": 1, "invalid_output": 1}


def test_authentication_error_stops_the_run_immediately(tmp_path):
    postings = [_posting(i) for i in range(14)]
    corpus = _corpus(tmp_path, postings)
    sample = _sample(tmp_path, "test-sample", corpus, [postings[0]])
    calls = []

    def rejected(**kwargs: Any) -> SimpleNamespace:
        calls.append(kwargs)
        raise anthropic.AuthenticationError(
            "invalid x-api-key",
            response=httpx2.Response(401, request=httpx2.Request("POST", "https://x.invalid")),
            body=None,
        )

    with pytest.raises(ValueError, match="non-retryable"):
        run_silver_labelling(
            corpus, tmp_path / "out", [sample], count=12, send=True, create_fn=rejected,
            workers=1,
        )
    assert len(calls) <= 2
