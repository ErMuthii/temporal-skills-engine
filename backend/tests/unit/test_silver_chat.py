"""Manual chat labelling exports only what is missing and imports replies safely."""

import json

import pytest
from test_silver_labels import FakeClaude, _corpus, _posting, _sample, run

from skillgap.market.silver_chat import (
    export_chat_batches,
    extract_results,
    import_chat_responses,
)

FAILING = {"Engineer 3", "Engineer 4", "Engineer 5"}


def _partial_run(tmp_path):
    """An API run that failed on three postings, leaving the rest for a chat to label."""
    postings = [_posting(i) for i in range(14)]
    corpus = _corpus(tmp_path, postings)
    sample = _sample(tmp_path, "test-sample", corpus, [postings[0]])
    first = run(
        corpus, tmp_path / "out", [sample], count=13, send=True,
        create_fn=FakeClaude(fail_titles=FAILING), workers=1,
    )
    assert first["labelled"] == 10 and first["completed"] is False
    return corpus, tmp_path / "out" / first["plan_id"], sample, first


def _reply(labels, *, wrap=True, extra=None):
    results = [{
        "id": label, "role_category": "software_engineering",
        "role_reason": "Builds services.",
        "mentions": [{"surface": "Python", "category": "programming_language"},
                     {"surface": "React Native", "category": "framework_or_library"}],
    } for label in labels] + (extra or [])
    body = json.dumps({"results": results})
    return f"Sure! Here are the labels:\n```json\n{body}\n```\nAnything else?" if wrap else body


def test_export_writes_only_unlabelled_postings_with_instructions_and_ids(tmp_path):
    corpus, run_dir, _, _ = _partial_run(tmp_path)
    result = export_chat_batches(corpus, run_dir)
    assert result["already_labelled"] == 10 and result["exported_now"] == 3
    assert result["batches"] == ["batch-001.md"]
    text = (run_dir / "chat" / "batch-001.md").read_text()
    assert "Reply with ONE JSON object" in text and "role_category must be one of" in text
    assert text.count("<posting id=") == 3 and 'id="P1"' in text and 'id="P3"' in text
    for title in FAILING:
        assert f"<title>{title}</title>" in text
    assert "<title>Engineer 2</title>" not in text  # already labelled by the API run
    mapping = json.loads((run_dir / "chat" / "batch-001.mapping.json").read_text())
    assert set(mapping["postings"]) == {"P1", "P2", "P3"}

    # A second export does not repeat what is already waiting, unless asked to.
    assert export_chat_batches(corpus, run_dir)["exported_now"] == 0
    assert export_chat_batches(corpus, run_dir, again=True)["exported_now"] == 3


def test_batches_respect_the_per_batch_and_size_limits(tmp_path):
    corpus, run_dir, _, _ = _partial_run(tmp_path)
    result = export_chat_batches(corpus, run_dir, per_batch=2)
    assert result["batches"] == ["batch-001.md", "batch-002.md"]
    again = export_chat_batches(corpus, run_dir, per_batch=2, again=True, limit=1)
    assert again["batches"] == ["batch-003.md"] and again["exported_now"] == 1


def test_a_batch_is_closed_early_when_its_text_would_get_too_long(tmp_path, monkeypatch):
    import skillgap.market.silver_chat as module

    corpus, run_dir, _, _ = _partial_run(tmp_path)
    monkeypatch.setattr(module, "MAX_BATCH_CHARS", 300)  # each synthetic posting is ~250 chars
    result = export_chat_batches(corpus, run_dir, per_batch=10)
    assert len(result["batches"]) == 3  # one posting each, though ten were allowed per batch


def test_import_stores_labels_like_the_api_path_and_completes_the_plan(tmp_path):
    corpus, run_dir, sample, _ = _partial_run(tmp_path)
    export_chat_batches(corpus, run_dir)
    (run_dir / "chat" / "batch-001.response.txt").write_text(_reply(["P1", "P2", "P3"]))
    result = import_chat_responses(corpus, run_dir, model_name="ChatGPT")
    assert result["imported"] == 3 and result["remaining"] == 0 and result["problems"] == []
    assert "All postings are labelled" in result["next"]

    rows = [json.loads(line) for line in (run_dir / "labels.jsonl").read_text().splitlines()]
    manual = [row for row in rows if row["provider"] == "chat_manual"]
    assert len(manual) == 3 and {row["model"] for row in manual} == {"ChatGPT"}
    assert {row["title"] for row in manual} == FAILING
    text = next(
        p for p in [_posting(i) for i in range(14)] if p.title == manual[0]["title"]
    ).description_text
    assert manual[0]["technical_role"] is True
    assert {text[m["start_char"]:m["end_char"]] for m in manual[0]["mentions"]} == {
        "Python", "React Native"
    }

    again = import_chat_responses(corpus, run_dir, model_name="ChatGPT")
    assert again["imported"] == 0 and again["already_labelled_skipped"] == 3

    # The ordinary command now only has to write the manifest, with the mixed sources recorded.
    finished = run(
        corpus, tmp_path / "out", [sample], count=13, send=True,
        create_fn=FakeClaude(), workers=1,
    )
    assert finished["completed"] is True
    manifest = json.loads((run_dir / "manifest.json").read_text())
    assert manifest["label_sources"] == {
        "chat_manual:ChatGPT": 3, "anthropic:claude-opus-5-5": 10,
    }


def test_import_tolerates_messy_replies_but_reports_what_it_could_not_use(tmp_path):
    corpus, run_dir, _, _ = _partial_run(tmp_path)
    export_chat_batches(corpus, run_dir)
    messy = json.dumps({"results": [
        {"id": "P1", "role_category": "Software Engineering", "role_reason": "x" * 500,
         "mentions": [{"surface": "Python", "category": "Programming Language"},
                      {"surface": "Imaginary", "category": "wizardry"}]},
        {"id": "P2", "role_category": "astronaut", "role_reason": "?", "mentions": []},
        {"id": "P9", "role_category": "data_ai", "role_reason": "?", "mentions": []},
    ]})
    (run_dir / "chat" / "batch-001.response.md").write_text("```\n" + messy + "\n```")
    result = import_chat_responses(corpus, run_dir, model_name="Gemini")
    assert result["imported"] == 1 and result["remaining"] == 2
    problems = " ".join(result["problems"])
    assert "P2" in problems and "ask again" in problems
    assert "unknown id 'P9'" in problems
    assert "P3: missing from the reply" in problems
    row = next(
        json.loads(line) for line in (run_dir / "labels.jsonl").read_text().splitlines()
        if json.loads(line)["provider"] == "chat_manual"
    )
    assert row["role_category"] == "software_engineering"
    assert len(row["role_reason"]) == 300
    by_surface = {m["surface"]: m["category"] for m in row["mentions"]}
    assert by_surface["Python"] == "programming_language"
    assert row["unlocated_surfaces"] == ["Imaginary"]


def test_unreadable_replies_and_unknown_files_are_reported_not_imported(tmp_path):
    corpus, run_dir, _, _ = _partial_run(tmp_path)
    export_chat_batches(corpus, run_dir)
    (run_dir / "chat" / "batch-001.response.txt").write_text("Sorry, I can't do that.")
    (run_dir / "chat" / "batch-077.response.txt").write_text(_reply(["P1"]))
    result = import_chat_responses(corpus, run_dir, model_name="Claude")
    assert result["imported"] == 0
    assert any("No JSON results found" in p for p in result["problems"])
    assert any("no matching export" in p for p in result["problems"])
    with pytest.raises(ValueError, match="which chat model"):
        import_chat_responses(corpus, run_dir, model_name=" ")


def test_extract_results_finds_json_in_common_reply_shapes():
    bare = '{"results": [{"id": "P1"}]}'
    assert extract_results(bare) == [{"id": "P1"}]
    assert extract_results("Here:\n```json\n" + bare + "\n```") == [{"id": "P1"}]
    assert extract_results("text " + bare + " more") == [{"id": "P1"}]
    assert extract_results('[{"id": "P1"}, {"id": "P2"}]') == [{"id": "P1"}, {"id": "P2"}]
    assert extract_results('{"id": "P1", "role_category": "data_ai"}')[0]["id"] == "P1"
    with pytest.raises(ValueError):
        extract_results("no json at all")
