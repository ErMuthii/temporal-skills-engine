"""Silver labelling is training-only, leak-proof, resumable and never invents offsets."""

import hashlib
import json
import re
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import anthropic
import httpx2
import pytest

from skillgap.annotation.groq_benchmark import GroqHTTPFailure
from skillgap.ingestion.manifest import sha256_file
from skillgap.market.corpus import PostingRecord, digest_json
from skillgap.market.silver_labels import (
    FatalLabelError,
    LabelFailure,
    MentionOut,
    QuotaPause,
    groq_completer,
    locate_mentions,
    run_silver_labelling,
    stratum_quotas,
)

# The Claude path is exercised through its create_fn seam; Groq has its own tests below.
run = partial(run_silver_labelling, provider="anthropic")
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
        run(corpus, tmp_path / "out", [], count=5)


def test_rejects_excluded_sample_from_another_corpus(tmp_path):
    postings = [_posting(i) for i in range(12)]
    corpus = _corpus(tmp_path, postings)
    sample = _sample(tmp_path, "test-sample", corpus, postings[:2])
    manifest = json.loads((sample / "manifest.json").read_text())
    manifest["corpus_id"] = "f" * 64
    (sample / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="does not match this corpus"):
        run(corpus, tmp_path / "out", [sample], count=5)


def test_dry_run_sends_nothing_and_excludes_by_key_and_by_text(tmp_path):
    postings = [_posting(i) for i in range(30)]
    duplicate_of_zero = _posting(30, text=postings[0].description_text)
    corpus = _corpus(tmp_path, [*postings, duplicate_of_zero])
    sample = _sample(tmp_path, "test-sample", corpus, postings[:4])
    fake = FakeClaude()
    summary = run(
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
    result = run(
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
    result = run(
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
    first = run(  # 13 eligible after the exclusion: the failing titles are in
        corpus, tmp_path / "out", [sample], count=13, send=True, create_fn=flaky, workers=1
    )
    assert first["completed"] is False and first["labelled"] == 11
    assert first["failed_this_session"] == {"api_error": 2}
    run_dir = tmp_path / "out" / first["plan_id"]
    failed = [json.loads(line) for line in (run_dir / "failures.jsonl").read_text().splitlines()]
    assert {row["kind"] for row in failed} == {"api_error"}
    assert not (run_dir / "manifest.json").exists()

    healthy = FakeClaude()
    second = run(
        corpus, tmp_path / "out", [sample], count=13, send=True, create_fn=healthy, workers=1
    )
    assert second["completed"] is True and second["labelled"] == 13
    assert sorted(healthy.titles()) == ["Engineer 3", "Engineer 4"]
    again = run(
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

    result = run(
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
        run(
            corpus, tmp_path / "out", [sample], count=12, send=True, create_fn=rejected,
            workers=1,
        )
    assert len(calls) <= 2


# ---- Groq free-tier provider -------------------------------------------------------------


def _groq_reply(role="software_engineering", mentions=("Python",), spent=(1000, 500)):
    body = {"role_category": role, "role_reason": "Synthetic reason.",
            "mentions": [{"surface": m, "category": "programming_language"} for m in mentions]}
    return {
        "id": "chatcmpl-synthetic",
        "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(body)}}],
        "usage": {"prompt_tokens": spent[0], "completion_tokens": spent[1]},
    }


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds

    def __call__(self) -> float:
        return self.now


def test_groq_completer_sends_strict_schema_and_maps_usage():
    payloads = []

    def request(payload, api_key):
        payloads.append((payload, api_key))
        return _groq_reply(spent=(1200, 300))

    clock = FakeClock()
    complete = groq_completer("key", "openai/gpt-oss-120b", request_fn=request,
                              sleep_fn=clock.sleep, clock=clock)
    reply = complete("system text", "user text")
    payload, key = payloads[0]
    assert key == "key" and payload["model"] == "openai/gpt-oss-120b"
    assert payload["response_format"]["json_schema"]["strict"] is True
    assert payload["temperature"] == 0 and payload["reasoning_effort"] == "low"
    assert [m["role"] for m in payload["messages"]] == ["system", "user"]
    assert reply.finish == "complete" and reply.request_id == "chatcmpl-synthetic"
    assert reply.usage["input_tokens"] == 1200 and reply.usage["output_tokens"] == 300


def test_groq_completer_paces_requests_to_respect_per_minute_limits():
    clock = FakeClock()
    complete = groq_completer(
        "key", "m", interval_seconds=10.0, request_fn=lambda *_: _groq_reply(),
        sleep_fn=clock.sleep, clock=clock,
    )
    for _ in range(3):
        complete("s", "u")
    assert clock.sleeps == [10.0, 10.0]


def test_groq_completer_retries_short_limits_but_pauses_on_daily_limits():
    clock = FakeClock()
    calls = []

    def short_then_ok(payload, api_key):
        calls.append(1)
        if len(calls) == 1:
            raise GroqHTTPFailure(429, 4.0, "rate_limit_exceeded")
        return _groq_reply()

    complete = groq_completer("k", "m", interval_seconds=0, request_fn=short_then_ok,
                              sleep_fn=clock.sleep, clock=clock)
    assert complete("s", "u").finish == "complete" and len(calls) == 2
    assert 5.0 in clock.sleeps  # waited Retry-After + 1

    def daily(payload, api_key):
        raise GroqHTTPFailure(429, 7200.0, "rate_limit_exceeded")

    with pytest.raises(QuotaPause) as paused:
        groq_completer("k", "m", interval_seconds=0, request_fn=daily,
                       sleep_fn=clock.sleep, clock=clock)("s", "u")
    assert paused.value.retry_after == 7200.0


def test_groq_completer_classifies_errors_and_truncation():
    clock = FakeClock()

    def failing(status):
        def request(payload, api_key):
            raise GroqHTTPFailure(status, None, None)
        return groq_completer("k", "m", interval_seconds=0, request_fn=request,
                              sleep_fn=clock.sleep, clock=clock)

    with pytest.raises(FatalLabelError):
        failing(401)("s", "u")
    with pytest.raises(LabelFailure) as bad_request:
        failing(400)("s", "u")  # one posting's invalid structured output must not end the run
    assert bad_request.value.kind == "api_error"
    with pytest.raises(LabelFailure) as error:
        failing(500)("s", "u")  # retried twice, then recorded for that posting only
    assert error.value.kind == "api_error"

    truncated = _groq_reply()
    truncated["choices"][0]["finish_reason"] = "length"
    complete = groq_completer("k", "m", interval_seconds=0, request_fn=lambda *_: truncated,
                              sleep_fn=clock.sleep, clock=clock)
    assert complete("s", "u").finish == "truncated"


def _groq_run(tmp_path, postings, request_fn, **kwargs):
    corpus = _corpus(tmp_path, postings)
    sample = _sample(tmp_path, "test-sample", corpus, [postings[0]])
    options = {"count": 10, "send": True, "provider": "groq", "api_key": "synthetic",
               "groq_request_fn": request_fn, "interval_seconds": 0, "workers": 1, **kwargs}
    return run_silver_labelling(corpus, tmp_path / "out", [sample], **options), corpus, sample


def test_groq_dry_run_reports_free_tier_sessions_without_a_key(tmp_path):
    postings = [_posting(i) for i in range(14)]
    corpus = _corpus(tmp_path, postings)
    sample = _sample(tmp_path, "test-sample", corpus, [postings[0]])
    summary = run_silver_labelling(corpus, tmp_path / "out", [sample], count=10, provider="groq")
    assert summary["provider"] == "groq" and summary["model"] == "openai/gpt-oss-120b"
    estimate = summary["free_tier_estimate"]
    assert estimate["session_token_budget"] == 180_000
    assert estimate["approx_postings_per_session"] >= 1
    assert "cheaper_models" not in summary and not (tmp_path / "out").exists()


def test_token_budget_stops_session_keeps_paid_work_and_resumes(tmp_path):
    postings = [_posting(i) for i in range(14)]
    calls = []

    def request(payload, api_key):
        calls.append(payload["messages"][1]["content"])
        return _groq_reply(spent=(1000, 500))

    first, corpus, sample = _groq_run(tmp_path, postings, request, token_budget=4000)
    assert first["completed"] is False and first["stopped_because"] == "token_budget"
    # Calls cost 1,500 tokens: the third crosses 4,000, so the fourth never starts.
    assert first["labelled"] == 3 and len(calls) == 3
    assert first["session_tokens"] == 4500
    assert first["measured_tokens_per_posting"] == 1500
    assert "rerun the same command" in first["note"]

    second = run(corpus, tmp_path / "out", [sample], count=10, send=True, provider="groq",
                 api_key="synthetic", groq_request_fn=request, interval_seconds=0,
                 workers=1, token_budget=0)
    assert second["completed"] is True and second["labelled"] == 10
    assert len(calls) == 10  # every posting was paid for exactly once
    manifest = json.loads(
        (tmp_path / "out" / second["plan_id"] / "manifest.json").read_text()
    )
    assert manifest["provider"] == "groq" and manifest["usage"]["input_tokens"] == 10_000


def test_daily_limit_pauses_the_run_without_recording_failures(tmp_path):
    postings = [_posting(i) for i in range(14)]
    calls = []

    def request(payload, api_key):
        calls.append(1)
        if len(calls) > 2:
            raise GroqHTTPFailure(429, 7200.0, "rate_limit_exceeded")
        return _groq_reply()

    result, _, _ = _groq_run(tmp_path, postings, request, token_budget=0)
    assert result["completed"] is False and result["stopped_because"] == "rate_limit"
    assert result["labelled"] == 2 and result["failed_this_session"] == {}
    assert "retry after about 7200s" in result["note"]
    assert not (tmp_path / "out" / result["plan_id"] / "failures.jsonl").exists()
