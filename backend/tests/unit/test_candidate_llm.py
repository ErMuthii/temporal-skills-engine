"""Bounded Groq triage is advisory, resumable and independent of the test set."""

import json

from skillgap.ingestion.manifest import sha256_file
from skillgap.market.candidate_llm import load_suggestions, run_triage
from skillgap.market.candidate_review import load_discovery


def _discovery(tmp_path):
    directory = tmp_path / "discovery" / ("a" * 64)
    directory.mkdir(parents=True)
    rows = [{
        "candidate_id": f"onet31:test-{index}",
        "example": f"Tool {index}",
        "unique_postings": 200 - index,
        "elements": [{"name": "Development environment software"}],
        "evidence": [{"role_family": "software_engineering", "title": "Build Engineer",
                      "excerpt": f"We use Tool {index} in production."}],
    } for index in range(21)]
    ranked = directory / "ranked.jsonl"
    ranked.write_text("".join(json.dumps(row) + "\n" for row in rows))
    (directory / "manifest.json").write_text(json.dumps({
        "identity": {"limit": None},
        "excluded_test_postings": 200,
        "ranked_sha256": sha256_file(ranked),
    }))
    return directory.parent


def _response(payload):
    rows = json.loads(payload["messages"][1]["content"])["candidates"]
    return {
        "choices": [{"finish_reason": "stop", "message": {"content": json.dumps({
            "items": [{"candidate_id": row["candidate_id"], "label": "not_technical",
                       "confidence": "high", "reason": "Context is not a learnable tool."}
                      for row in rows],
        })}}],
        "usage": {"prompt_tokens": 200, "completion_tokens": 80, "total_tokens": 280},
    }


def test_triage_dry_run_and_resume_without_duplicate_calls(tmp_path):
    discovery = _discovery(tmp_path)
    output = tmp_path / "output"
    dry = run_triage(discovery, output, min_postings=1, max_candidates=21)
    assert dry["sent_fields"] == ["candidate_id", "name"]
    assert dry["candidates"] == 21
    assert dry["requests"] == 2
    assert run_triage(discovery, output, min_postings=1, max_candidates=21,
                      batch_size=5)["requests"] == 5
    assert not output.exists()
    first_calls = 0

    def fails_second(payload, _api_key):
        nonlocal first_calls
        first_calls += 1
        if first_calls == 2:
            raise OSError("temporary outage")
        return _response(payload)

    partial = run_triage(
        discovery, output, min_postings=1, max_candidates=21, send=True,
        api_key="test", request_fn=fails_second, sleep_fn=lambda _: None,
        interval_seconds=0,
    )
    assert partial["completed"] is False
    assert first_calls == 2
    assert (output / dry["plan_id"] / "batch-001.json").exists()
    second_calls = 0

    def completes(payload, _api_key):
        nonlocal second_calls
        second_calls += 1
        return _response(payload)

    complete = run_triage(
        discovery, output, min_postings=1, max_candidates=21, send=True,
        api_key="test", request_fn=completes, sleep_fn=lambda _: None,
        interval_seconds=0,
    )
    assert complete["completed"] is True
    assert complete["decision_counts"] == {"reject": 21}
    assert second_calls == 1
    assert complete["usage"]["total_tokens"] == 560
    suggestions = [json.loads(line) for line in
                   (output / dry["plan_id"] / "suggestions.jsonl").read_text().splitlines()]
    assert len(suggestions) == 21
    assert all(row["source"] == "groq_suggestion_only" for row in suggestions)
    discovery_id, _, ranked = load_discovery(discovery)
    visible = load_suggestions(output, discovery_id, ranked)
    assert len(visible) == 21
    assert all(row["decision"] == "reject" for row in visible.values())
    assert all(row["version"].endswith("name-only") for row in visible.values())
    legacy_folder = output / ("b" * 64)
    legacy_folder.mkdir()
    (legacy_folder / "metadata.json").write_text(json.dumps({
        "version": "onet-candidate-triage/v1", "completed": True,
        "discovery_id": discovery_id, "excluded_test_postings": 200,
        "plan_id": legacy_folder.name, "candidate_count": 1,
    }))
    (legacy_folder / "suggestions.jsonl").write_text(json.dumps({
        "candidate_id": ranked[0]["candidate_id"],
        "candidate_sha256": suggestions[0]["candidate_sha256"],
        "plan_id": legacy_folder.name, "decision": "approve_new",
        "target_skill_id": None, "canonical_name": ranked[0]["example"],
        "confidence": "high", "reason": "Old context model proposal",
    }) + "\n")
    assert load_suggestions(output, discovery_id, ranked)[ranked[0]["candidate_id"]][
        "decision"
    ] == "reject"


def test_invalid_model_label_becomes_uncertain(tmp_path):
    discovery = _discovery(tmp_path)

    def inconsistent(payload, _api_key):
        response = _response(payload)
        items = json.loads(response["choices"][0]["message"]["content"])["items"]
        items[0].update(label="invented_label")
        response["choices"][0]["message"]["content"] = json.dumps({"items": items})
        return response

    result = run_triage(
        discovery, tmp_path / "out", min_postings=1, max_candidates=6, send=True,
        api_key="test", request_fn=inconsistent,
    )
    assert result["completed"] is True
    assert result["decision_counts"] == {"uncertain": 1, "reject": 5}


def test_only_name_and_opaque_id_are_transmitted(tmp_path):
    discovery = _discovery(tmp_path)
    seen = []

    def capture(payload, _api_key):
        seen.extend(json.loads(payload["messages"][1]["content"])["candidates"])
        return _response(payload)

    run_triage(discovery, tmp_path / "out", min_postings=1, max_candidates=6,
               send=True, api_key="test", request_fn=capture)
    assert len(seen) == 6
    assert all(set(row) == {"candidate_id", "name"} for row in seen)
