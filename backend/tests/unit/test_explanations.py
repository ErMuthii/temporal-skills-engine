"""Explanations are deterministic, and every number must trace back to the report."""

from collections import Counter
from typing import Any

import pytest

from skillgap.market.explanations import (
    ExplanationError,
    explain_skill,
    validate_explanation,
)
from skillgap.market.statistics import assemble_statistics

PERIODS = ["2026-06", "2026-07", "2026-08", "2026-09"]


def _report(
    totals: dict[str, int], processed: dict[str, int], skills: dict[str, dict[str, int]],
    *, filters: dict[str, Any] | None = None, names: dict[str, str] | None = None,
) -> dict[str, Any]:
    distinct = {sid: Counter(by_period) for sid, by_period in skills.items()}
    stats = assemble_statistics(
        PERIODS, Counter(totals), Counter(processed), distinct,
        Counter({(sid, p): n for sid, by in skills.items() for p, n in by.items()}), 0,
        names or {sid: sid.split(":")[1].title() for sid in skills},
        Counter({p: max((by.get(p, 0) for by in skills.values()), default=0) for p in PERIODS}),
    )
    return {
        "corpus_id": "c" * 64, "batch_id": "b" * 64,
        "filters": filters or {"role": None, "country": None},
        "source_version": "revision-x",
        "extraction_config": {"taxonomy_version": "local-skills/test"},
        "limitations": ["A synthetic limitation."], **stats,
    }


FULL = {p: 100 for p in PERIODS}


def _texts(explanation):
    return [sentence["text"] for sentence in explanation["sentences"]]


def test_rising_skill_gets_validated_sentences_with_exact_numbers():
    report = _report(FULL, FULL, {
        "skill:python": {"2026-06": 40, "2026-07": 42, "2026-08": 44, "2026-09": 55},
        "skill:rust": {"2026-06": 5, "2026-07": 5, "2026-08": 6, "2026-09": 6},
    })
    explanation = explain_skill(report, "skill:python")
    text = _texts(explanation)
    assert explanation["validated"] is True and explanation["period"] == "2026-09"
    assert text[0] == "In September 2026, Python was mentioned in 55 of 100 tech postings (55.00%)."
    assert text[1] == ("That is up 11.00 percentage points from August 2026 (44.00%), "
                       "a relative increase of 25.0%.")
    assert "ranged from 40.00% to 55.00%" in text[2]
    assert "moving up 15.00 percentage points overall" in text[2]
    assert "ranks 1 of the 2 tracked skills mentioned in September 2026" in text[3]
    assert explanation["caveats"] and "does not show that the employer requires" in \
        explanation["caveats"][0]


def test_falling_unchanged_and_first_month_wording():
    report = _report(FULL, FULL, {
        "skill:java": {"2026-06": 50, "2026-07": 40, "2026-08": 40, "2026-09": 30},
    })
    assert "down 10.00 percentage points from June 2026 (50.00%), a relative decrease of 20.0%" \
        in " ".join(_texts(explain_skill(report, "skill:java", "2026-07")))
    assert "unchanged from July 2026 (40.00%) to two decimal places" in \
        " ".join(_texts(explain_skill(report, "skill:java", "2026-08")))
    first = _texts(explain_skill(report, "skill:java", "2026-06"))
    assert any("first month in the data window" in sentence for sentence in first)


def test_comparison_withheld_reasons_are_stated_not_guessed():
    totals = {"2026-06": 100, "2026-07": 100, "2026-08": 10, "2026-09": 100}
    processed = {"2026-06": 100, "2026-07": 60, "2026-08": 10, "2026-09": 100}
    report = _report(totals, processed, {"skill:go": {p: 5 for p in PERIODS}})
    small = " ".join(_texts(explain_skill(report, "skill:go", "2026-08")))
    assert "extraction for July 2026 was incomplete" in small
    after_small = " ".join(_texts(explain_skill(report, "skill:go", "2026-09")))
    assert "August 2026 has only 10 postings in this view, below the 30 needed" in after_small
    incomplete = " ".join(_texts(explain_skill(report, "skill:go", "2026-07")))
    assert "withheld because extraction has covered only 60 of 100 postings" in incomplete


def test_scope_phrase_and_names_with_digits():
    report = _report(
        FULL, FULL, {"skill:neo4j": {p: 3 for p in PERIODS}},
        filters={"role": "software_engineering", "country": "United States"},
        names={"skill:neo4j": "Neo4j"},
    )
    assert "3 of 100 software engineering postings in United States" in \
        _texts(explain_skill(report, "skill:neo4j"))[0]
    unknown = _report(FULL, FULL, {"skill:neo4j": {p: 3 for p in PERIODS}},
                      filters={"role": "data_ai", "country": "Unknown"})
    assert "100 data and AI postings with an unknown country" in \
        _texts(explain_skill(unknown, "skill:neo4j"))[0]


def test_unknown_skill_or_period_is_rejected():
    report = _report(FULL, FULL, {"skill:go": {p: 5 for p in PERIODS}})
    with pytest.raises(ValueError, match="Skill is not in this report"):
        explain_skill(report, "skill:missing")
    with pytest.raises(ValueError, match="Period is not in this report"):
        explain_skill(report, "skill:go", "2030-01")


def test_validator_catches_every_kind_of_tampering():
    report = _report(FULL, FULL, {
        "skill:python": {"2026-06": 40, "2026-07": 42, "2026-08": 44, "2026-09": 55},
    })
    good = explain_skill(report, "skill:python")
    assert validate_explanation(good, report) == []

    def tampered(change):
        copy = {**good, "sentences": [dict(s) for s in good["sentences"]],
                "facts": {k: dict(v) for k, v in good["facts"].items()}}
        change(copy)
        return validate_explanation(copy, report)

    # An invented number inside the prose (what an LLM rewrite might do).
    assert any("not backed by a fact" in p for p in tampered(
        lambda e: e["sentences"][0].update(text=e["sentences"][0]["text"] + " That is 99% more.")))
    # A fact whose displayed value no longer matches the report.
    assert any("but the report gives" in p for p in tampered(
        lambda e: e["facts"]["share"].update(rendered="56.00%")))
    # A sentence that no longer contains the fact it claims to cite.
    assert any("does not contain its fact" in p for p in tampered(
        lambda e: e["sentences"][0].update(text="Python is popular.")))
    # A fact pointing at data that does not exist.
    assert any("cannot be found" in p for p in tampered(
        lambda e: e["facts"]["count"].update(source="skills[skill:nope].name")))
    # A wrong direction word is a false claim even though it has no digits.
    assert any("but the report gives" in p for p in tampered(
        lambda e: e["facts"]["direction"].update(rendered="down")))
    # Valid text checked against a report that has since changed.
    newer = _report(FULL, FULL, {
        "skill:python": {"2026-06": 40, "2026-07": 42, "2026-08": 44, "2026-09": 60},
    })
    assert validate_explanation(good, newer)


def test_data_changing_between_generation_and_validation_fails_closed(monkeypatch):
    import skillgap.market.explanations as module

    report = _report(FULL, FULL, {"skill:python": {p: 10 for p in PERIODS}})
    real, seen = module._value, set()

    def drifting(current_report, source):
        value = real(current_report, source)
        if source in seen and isinstance(value, int | float):
            return value + 1  # the second read of a source sees different data
        seen.add(source)
        return value

    monkeypatch.setattr(module, "_value", drifting)
    with pytest.raises(ExplanationError, match="but the report gives"):
        explain_skill(report, "skill:python")


def test_explanation_endpoint_serves_validated_sentences(client, monkeypatch):
    import skillgap.api.routes.market as routes

    report = _report(FULL, FULL, {"skill:python": {"2026-06": 40, "2026-07": 42,
                                                    "2026-08": 44, "2026-09": 55}})
    seen = {}

    async def fake_report(session, batch_id, *, role=None, country=None):
        seen.update(batch_id=batch_id, role=role, country=country)
        return report

    monkeypatch.setattr(routes, "trend_report", fake_report)
    response = client.get(
        "/api/v1/market/batches/b1/skills/skill:python/explanation",
        params={"period": "2026-08", "role": "data_ai", "country": "Kenya"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["validated"] is True and body["period"] == "2026-08"
    assert body["sentences"][0]["text"].startswith("In August 2026, Python was mentioned in 44")
    assert seen == {"batch_id": "b1", "role": "data_ai", "country": "Kenya"}
    assert all(set(s["facts"]) <= set(body["facts"]) for s in body["sentences"])

    assert client.get(
        "/api/v1/market/batches/b1/skills/skill:missing/explanation"
    ).status_code == 404
    assert client.get(
        "/api/v1/market/batches/b1/skills/skill:python/explanation?period=2026-13"
    ).status_code == 422


def test_explanation_endpoint_withholds_text_that_fails_validation(client, monkeypatch):
    import skillgap.api.routes.market as routes

    report = _report(FULL, FULL, {"skill:python": {p: 10 for p in PERIODS}})

    async def fake_report(session, batch_id, *, role=None, country=None):
        return report

    def broken(report_, skill_id, period=None):
        raise ExplanationError("fact 'share' disagrees")

    monkeypatch.setattr(routes, "trend_report", fake_report)
    monkeypatch.setattr(routes, "explain_skill", broken)
    response = client.get("/api/v1/market/batches/b1/skills/skill:python/explanation")
    assert response.status_code == 500
    assert "withheld" in response.json()["detail"] and "sentences" not in response.json()


def test_the_processed_count_is_mentioned_only_when_extraction_is_incomplete():
    skills = {"skill:go": {p: 5 for p in PERIODS}}
    complete = " ".join(_texts(explain_skill(_report(FULL, FULL, skills), "skill:go")))
    assert "processed" not in complete
    partial_processed = {**FULL, "2026-09": 60}
    partial = _texts(explain_skill(_report(FULL, partial_processed, skills), "skill:go", "2026-08"))
    assert partial[-1] == (
        "Extraction is still running for this view: 360 of 400 postings have been processed."
    )
