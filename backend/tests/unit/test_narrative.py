"""A writer may reword a checked explanation but never change what it says."""

import json
from collections import Counter
from typing import Any

from skillgap.market.explanations import explain_skill
from skillgap.market.narrative import WriterUnavailable, write_explanation
from skillgap.market.statistics import assemble_statistics

PERIODS = ["2026-08", "2026-09"]


def _report() -> dict[str, Any]:
    skills = {"skill:python": {"2026-08": 44, "2026-09": 55},
              "skill:rust": {"2026-08": 6, "2026-09": 6}}
    stats = assemble_statistics(
        PERIODS, Counter({p: 100 for p in PERIODS}), Counter({p: 100 for p in PERIODS}),
        {sid: Counter(by) for sid, by in skills.items()},
        Counter({(sid, p): n for sid, by in skills.items() for p, n in by.items()}), 0,
        {"skill:python": "Python", "skill:rust": "Rust"},
        Counter({p: 55 for p in PERIODS}),
    )
    return {"corpus_id": "c" * 64, "batch_id": "b" * 64, "batch_status": "completed",
            "filters": {"role": None, "country": None}, "source_version": "revision-x",
            "extraction_config": {"taxonomy_version": "local-skills/test"}, **stats}


def _writer(sentences: list[dict[str, Any]] | str):
    def complete(system: str, user: str, model: str) -> tuple[str, dict[str, Any]]:
        first = json.loads(user)["sentences"][0]
        assert first["facts"]["share"]["text"] == "55.00%"
        return (sentences if isinstance(sentences, str) else json.dumps(
            {"sentences": [sentence["text"] for sentence in sentences]}
        )), {"output_tokens": 50}
    return complete


def _template() -> tuple[dict[str, Any], dict[str, Any]]:
    report = _report()
    return report, explain_skill(report, "skill:python")


def _run(changes: dict[int, str] | str, facts: dict[int, list[str]] | None = None) -> dict:
    """Send the template back with some sentences reworded (or raw text from the writer)."""
    report, template = _template()
    if isinstance(changes, str):
        return write_explanation(template, report, "groq", "test-model", _writer(changes))
    sentences = [
        {"text": changes.get(index, sentence["text"]),
         "facts": (facts or {}).get(index, sentence["facts"])}
        for index, sentence in enumerate(template["sentences"])
    ]
    return write_explanation(template, report, "groq", "test-model", _writer(sentences))


def test_a_faithful_rewrite_is_shown_with_its_provenance() -> None:
    result = _run({
        0: "Python appeared in 55 of 100 tech postings in September 2026, which is 55.00%.",
        1: "That is up 11.00 percentage points, the difference between the monthly shares, "
           "from August 2026 (44.00%), a relative increase of 25.0%.",
    })
    assert result["writer"]["provider"] == "groq"
    assert result["writer"]["model"] == "test-model"
    assert result["sentences"][0]["text"].startswith("Python appeared in 55 of 100")


def test_a_wrong_number_falls_back_to_the_template() -> None:
    result = _run({0: "Python appeared in 55 of 100 tech postings in September 2026 (56%)."})
    assert result["writer"]["provider"] == "template"
    assert result["writer"]["requested"] == "groq"
    assert result["sentences"][0]["text"].startswith("In September 2026, Python was mentioned")


def test_a_direction_the_facts_do_not_support_is_rejected() -> None:
    result = _run({1: "That fell, which is up 11.00 percentage points from August 2026 "
                       "(44.00%), a relative increase of 25.0%."})
    assert "direction" in result["writer"]["fallback_reason"]


def test_forecasts_advice_and_demand_claims_are_rejected() -> None:
    for claim in ("so employers will want it more", "so you should learn it",
                  "showing strong demand"):
        _, template = _template()
        result = _run({0: template["sentences"][0]["text"][:-1] + f", {claim}."})
        assert result["writer"]["provider"] == "template", claim


def test_merging_or_dropping_facts_falls_back() -> None:
    _, template = _template()
    merged = _run(json.dumps({"sentences": [template["sentences"][0]["text"]]}))
    assert "expected" in merged["writer"]["fallback_reason"]
    dropped = _run({0: "Python appeared in 55 of 100 tech postings in September 2026."})
    assert "does not contain its fact 'share'" in dropped["writer"]["fallback_reason"]
    assert _run("not json")["writer"]["fallback_reason"] == "The writer returned malformed JSON"


def test_a_range_cannot_be_retold_as_a_start_and_end() -> None:
    _, template = _template()
    index = next(i for i, sentence in enumerate(template["sentences"])
                 if "low" in sentence["facts"])
    facts = template["facts"]
    text = (f"From {facts['first']['rendered']} to {facts['last']['rendered']}, its share "
            f"moved {facts['span_direction']['rendered']} from {facts['low']['rendered']} to "
            f"{facts['high']['rendered']}, {facts['span']['rendered']} percentage points overall.")
    assert "range" in _run({index: text})["writer"]["fallback_reason"]


def test_an_unreachable_writer_falls_back_quietly() -> None:
    report, template = _template()

    def down(*_: str) -> tuple[str, dict[str, Any]]:
        raise WriterUnavailable("Ollama: ConnectError")

    result = write_explanation(template, report, "ollama", "local-model", down)
    assert result["sentences"] == template["sentences"]
    assert result["writer"]["fallback_reason"] == "Ollama: ConnectError"
    assert write_explanation(template, report, "template")["writer"]["provider"] == "template"
