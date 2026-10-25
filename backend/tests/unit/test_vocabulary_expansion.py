"""Open-vocabulary discovery, Groq triage and recording, on synthetic data only."""

import json
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from skillgap.annotation.suggestions import alias_matches
from skillgap.annotation.taxonomy import TechnologyTerm, TechnologyVocabulary
from skillgap.database.models import MarketCandidateDecision
from skillgap.market import vocabulary_expansion as expansion
from skillgap.market.candidate_promotion import build_vocabulary
from skillgap.market.candidate_review import candidate_hash
from skillgap.market.vocabulary_triage import (
    parse_items,
    plan_decisions,
    run_triage,
    shortlist,
)

KAFKA = TechnologyTerm(
    id="skill:kafka", name="Apache Kafka", category="Data and AI", kind="tool", aliases=[]
)
VOCABULARY = TechnologyVocabulary(version="local-skills/test", terms=[KAFKA])


def test_surfaces_drop_phrasing_titles_and_known_names_and_fold_plurals() -> None:
    harvest = [{"posting_key": "a" * 64, "spans": [
        {"surface": "Hands-on experience", "label": "technical skill"},
        {"surface": "Senior Platform Engineer", "label": "technical skill"},
        {"surface": "apache kafka", "label": "software tool"},
        {"surface": "LLMs", "label": "technical concept"},
        {"surface": "LLM", "label": "technical concept"},
        {"surface": "design", "label": "technical concept"},
        {"surface": "throughput", "label": "technical concept"},
    ]}]
    groups = expansion.collect_surfaces(harvest, [], [], expansion.vocabulary_labels(VOCABULARY))
    assert set(groups) == {"llm"}
    assert groups["llm"]["surfaces"] == Counter({"LLMs": 1, "LLM": 1})


def test_ordinary_words_need_a_product_label_and_two_sightings() -> None:
    def posting(index: int, *spans: tuple[str, str]) -> dict[str, Any]:
        return {"posting_key": f"{index:064x}",
                "spans": [{"surface": surface, "label": label} for surface, label in spans]}

    harvest = [
        posting(1, ("Cursor", "software tool"), ("Reliability", "technical concept"),
                ("Datadog", "software tool")),
        posting(2, ("Cursor", "software tool"), ("Reliability", "technical concept"),
                ("Wiz", "software tool")),
    ]
    groups = expansion.collect_surfaces(
        harvest, [], [], {}, frozenset({"cursor", "reliability"})
    )
    # Datadog and Wiz were each seen once and nothing else vouches for them.
    assert set(groups) == {"cursor"}


def test_silver_surfaces_only_come_from_the_discovery_half() -> None:
    discovery_key, measurement_key = "0" * 64, "1" * 64
    silver = [(discovery_key, ["Wiz"]), (measurement_key, ["CrowdStrike"])]
    groups = expansion.collect_surfaces([], silver, [], {})
    assert set(groups) == {"wiz"}


def test_counting_is_case_blind_with_an_exact_case_tally(monkeypatch: pytest.MonkeyPatch) -> None:
    postings = [
        SimpleNamespace(posting_key=f"{index:064x}", text_sha256=str(index), description_text=text)
        for index, text in enumerate([
            "Ship features with Cursor and Python.",
            "Move the cursor to the cell.",
            "Unrelated text.",
            "Held-out posting about Cursor.",
        ])
    ]
    monkeypatch.setattr(expansion, "iter_corpus_records", lambda *_: iter(postings))
    groups = {"cursor": {"surfaces": Counter({"Cursor": 2}), "sample_postings": 1,
                         "labels": Counter(), "sources": Counter({"gliner": 1})}}
    rows, scanned, skipped = expansion.count_candidates(
        Path("unused"), {}, groups, {postings[3].posting_key}, set()
    )
    assert (scanned, skipped) == (3, 1)
    assert rows[0]["unique_postings"] == 2
    assert rows[0]["exact_case_postings"] == 1
    assert rows[0]["candidate_id"].startswith("open:")


def test_match_case_terms_ignore_lowercase_words() -> None:
    term = TechnologyTerm(
        id="skill:cursor", name="Cursor", category="Development tools and methods",
        kind="tool", aliases=[], match_case=True,
    )
    found = [match.group() for _, match in alias_matches("Cursor helps; move the cursor.", [term])]
    assert found == ["Cursor"]


def _candidate(name: str, postings: int = 50, **extra: Any) -> dict[str, Any]:
    return {"candidate_id": "open:" + name.casefold().replace(" ", "-"), "example": name,
            "variants": [], "unique_postings": postings, "evidence": [
                {"posting_key": "a" * 64, "surface": name, "excerpt": f"Experience with {name}."}
            ], **extra}


def test_shortlist_offers_close_existing_names_only() -> None:
    entries = [(KAFKA.id, KAFKA.name, []), ("skill:excel", "Microsoft Excel", ["Excel"])]
    assert shortlist(_candidate("Kafka"), entries) == [
        {"skill_id": "skill:kafka", "name": "Apache Kafka"}
    ]
    assert shortlist(_candidate("Wireshark"), entries) == []


def _item(candidate_id: str, decision: str, **extra: Any) -> dict[str, Any]:
    return {"candidate_id": candidate_id, "decision": decision, "target_skill_id": "",
            "canonical_name": "", "kind": "", "category": "", "match_case": False,
            "confidence": "high", "reason": "Synthetic reason.", **extra}


def _response(items: list[dict[str, Any]]) -> dict[str, Any]:
    return {"choices": [{"finish_reason": "stop",
                         "message": {"content": json.dumps({"items": items})}}],
            "usage": {"total_tokens": 100}}


def test_ordinary_words_match_case_and_are_never_merged() -> None:
    word, net = _candidate("Word"), _candidate("NET")
    proposals = {
        word["candidate_id"]: _item(word["candidate_id"], "new", canonical_name="Microsoft Word",
                                    kind="tool", category="Productivity and business systems"),
        net["candidate_id"]: _item(net["candidate_id"], "alias", target_skill_id="skill:kafka"),
    }
    planned, counts = plan_decisions(
        [word, net], proposals, VOCABULARY, set(), frozenset({"word", "net"})
    )
    assert [(payload.decision, extra["match_case"]) for _, payload, extra in planned] == [
        ("approve_new", True)]
    assert counts["left_for_review"] == 1


def test_missing_proposals_wait_for_a_person() -> None:
    rows = [{"candidate_id": "open:a", "possible_existing": []},
            {"candidate_id": "open:b", "possible_existing": []}]
    items = parse_items(_response([_item("open:b", "reject")]), rows)
    assert [(item["candidate_id"], item["confidence"]) for item in items] == [
        ("open:a", "low"), ("open:b", "high")]
    candidate = _candidate("A")
    candidate["candidate_id"] = "open:a"
    planned, counts = plan_decisions([candidate], {"open:a": items[0]}, VOCABULARY, set())
    assert planned == [] and counts["left_for_review"] == 1


def test_invalid_alias_targets_become_low_confidence_rejections() -> None:
    rows = [{"candidate_id": "open:x", "possible_existing": []}]
    [item] = parse_items(_response([_item("open:x", "alias", target_skill_id="skill:made-up")]),
                         rows)
    assert (item["decision"], item["confidence"]) == ("reject", "low")


def test_triage_lets_later_spellings_merge_into_earlier_approvals(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from skillgap.market import vocabulary_triage

    first = [_candidate(f"Tool {index}", 100 - index) for index in range(12)]
    llm, llms = _candidate("Large language models", 40), _candidate("LLM", 30)
    ranked = [*first, llm, llms]
    monkeypatch.setattr(vocabulary_triage, "load_discovery", lambda _: ("run", {}, ranked))
    seen: list[dict[str, Any]] = []

    def request(payload: dict[str, Any], _key: str) -> dict[str, Any]:
        rows = json.loads(payload["messages"][1]["content"])["candidates"]
        seen.append(rows)
        items = []
        for row in rows:
            if row["name"] == "Large language models":
                items.append(_item(row["candidate_id"], "new",
                                   canonical_name="Large language models", kind="concept",
                                   category="Data and AI"))
            elif row["name"] == "LLM":
                options = [option["skill_id"] for option in row["possible_existing"]]
                items.append(_item(row["candidate_id"], "alias", target_skill_id=options[0])
                             if options else _item(row["candidate_id"], "reject"))
            else:
                items.append(_item(row["candidate_id"], "reject"))
        return _response(items)

    result = run_triage(tmp_path, tmp_path / "out", VOCABULARY, send=True, api_key="test",
                        request_fn=request, sleep_fn=lambda _: None)
    assert result["completed_batches"] == 2 and result["stopped"] is None
    # Replaying checkpoints sends nothing new.
    again = run_triage(tmp_path, tmp_path / "out", VOCABULARY, send=True, api_key="test",
                       request_fn=lambda *_: pytest.fail("resent"), sleep_fn=lambda _: None)
    assert again["completed_batches"] == 2


def test_only_confident_proposals_are_recorded_and_names_never_collide() -> None:
    new, medium, clash, dead = (_candidate(name) for name in (
        "Wiz", "Ray", "apache-kafka", "Helm charts"))
    proposals = {
        new["candidate_id"]: _item(new["candidate_id"], "new", canonical_name="Wiz",
                                   kind="tool", category="Networks and security"),
        medium["candidate_id"]: _item(medium["candidate_id"], "new", canonical_name="Ray",
                                      kind="framework", category="Data and AI",
                                      confidence="medium"),
        clash["candidate_id"]: _item(clash["candidate_id"], "new",
                                     canonical_name="Apache Kafka", kind="tool",
                                     category="Data and AI"),
        dead["candidate_id"]: _item(dead["candidate_id"], "alias",
                                    target_skill_id="skill:open:never-approved"),
    }
    planned, counts = plan_decisions(
        [new, medium, clash, dead], proposals, VOCABULARY, set()
    )
    decisions = {candidate["example"]: (payload.decision, payload.target_skill_id, extra)
                 for candidate, payload, extra in planned}
    assert decisions["Wiz"][0] == "approve_new"
    assert decisions["Wiz"][2] == {"kind": "tool", "category": "Networks and security",
                                   "match_case": False}
    assert decisions["apache-kafka"][:2] == ("merge_alias", "skill:kafka")
    assert "Ray" in decisions  # a medium-confidence framework is a named product
    assert "Helm charts" not in decisions
    assert counts["left_for_review"] == 1


def test_promotion_merges_into_skills_approved_in_the_same_run() -> None:
    llm = _candidate("Large language models", variants=["large language model"])
    short = _candidate("LLMs", variants=["LLM"])

    def decision(candidate: dict[str, Any], outcome: str, **extra: Any) -> MarketCandidateDecision:
        return MarketCandidateDecision(
            decision_id=len(candidate["example"]), discovery_id="open-run",
            candidate_id=candidate["candidate_id"], candidate_sha256=candidate_hash(candidate),
            decision=outcome, note="Groq auto-accepted, provisional",
            reviewer_user_id="groq-auto:x",
            reviewed_at=datetime(2026, 1, 1, tzinfo=UTC), **extra,
        )

    vocabulary, manifest = build_vocabulary(
        VOCABULARY, [llm, short], [
            decision(short, "merge_alias", target_skill_id="skill:" + llm["candidate_id"]),
            decision(llm, "approve_new", approved_name="Large language models",
                     kind="concept", category="Data and AI", match_case=False),
        ], {"onet-run", "open-run"},
    )
    term = next(term for term in vocabulary.terms if term.name == "Large language models")
    assert term.kind == "concept" and term.category == "Data and AI"
    assert set(term.aliases) == {"large language model", "LLMs", "LLM"}
    assert manifest["counts"] == {"approved_new": 1, "merged_aliases": 1, "rejected": 0,
                                  "total_terms": 2}


def test_wikidata_disagreement_leaves_a_new_skill_for_a_person() -> None:
    same, person, kind, agreed = (_candidate(name) for name in (
        "Kafka Streams", "Jane Kamau", "Dagster", "Wiz"))
    proposals = {
        row["candidate_id"]: _item(row["candidate_id"], "new", canonical_name=row["example"],
                                   kind="tool", category="Data and AI")
        for row in (same, person, kind, agreed)
    }
    hints = {
        same["candidate_id"]: {"same_entity_as": "skill:kafka", "kind_hint": "tool"},
        person["candidate_id"]: {"denied": True},
        kind["candidate_id"]: {"kind_hint": "language"},
        agreed["candidate_id"]: {"kind_hint": "tool", "same_entity_as": None},
    }
    planned, counts = plan_decisions([same, person, kind, agreed], proposals, VOCABULARY,
                                     set(), frozenset(), hints)
    assert [candidate["example"] for candidate, _, _ in planned] == ["Wiz"]
    assert (counts["wikidata_same_entity"], counts["wikidata_denied_type"],
            counts["wikidata_kind_conflict"], counts["left_for_review"]) == (1, 1, 1, 3)


def test_windowed_predictions_keep_chunk_offsets() -> None:
    chunk = "Build pipelines with Dagster and dbt for analytics"

    def predict(text: str) -> list[dict[str, Any]]:
        return [{"text": word, "start": text.index(word), "end": text.index(word) + len(word)}
                for word in ("Dagster", "dbt") if word in text]

    rows = expansion.windowed(predict, words_per_window=3)(chunk)
    assert [(chunk[row["start"]:row["end"]], row["text"]) for row in rows] == [
        ("Dagster", "Dagster"), ("dbt", "dbt")]
