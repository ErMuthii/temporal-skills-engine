import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from skillgap.annotation.taxonomy import TechnologyTerm, TechnologyVocabulary
from skillgap.database.models import MarketCandidateDecision
from skillgap.ingestion.manifest import sha256_file
from skillgap.market.candidate_review import DecisionInput
from skillgap.market.vocabulary_cycle import (
    AUDIT_MINIMUM,
    audit_decision,
    audit_outcomes,
    audit_queue,
    audit_sample,
    candidate_hints,
    cycle_summaries,
    triage_order,
)
from skillgap.taxonomy import wikidata

CONFIG = wikidata.load_config()
SOFTWARE = CONFIG["kind_roots"]["framework"][0]
PERSON = "Q5"
NOW = datetime(2026, 10, 25, tzinfo=UTC)


def decision(number: int, candidate: str, verdict: str, reviewer: str = "groq-auto:model",
             target: str | None = None) -> MarketCandidateDecision:
    return MarketCandidateDecision(
        decision_id=number, discovery_id="d1", candidate_id=candidate, candidate_sha256="x",
        decision=verdict, target_skill_id=target, approved_name=candidate.title(), note="",
        reviewer_user_id=reviewer, reviewed_at=NOW, kind="tool",
    )


def snapshot() -> wikidata.Snapshot:
    return wikidata.Snapshot(
        snapshot_id="s1", retrieved_at="2026-10-25",
        label_matches={
            "Dagster": [{"qid": "Q100", "basis": "label"}],
            "Airflow": [{"qid": "Q200", "basis": "label"}],
            "Jane Kamau": [{"qid": "Q300", "basis": "label"}],
            "Compose": [{"qid": "Q400", "basis": "label"}],
        },
        items={
            "Q100": {"label": "Dagster", "description": "data orchestration software"},
            "Q200": {"label": "Apache Airflow", "description": "workflow management software"},
            "Q300": {"label": "Jane Kamau", "description": "human"},
            "Q400": {"label": "Compose", "description": "container orchestration software"},
        },
        # Wikidata files software under creative work; that alone must not deny it.
        roots={"Q100": {SOFTWARE}, "Q200": {SOFTWARE}, "Q300": {PERSON},
               "Q400": {SOFTWARE, "Q17537576"}},
        edges={}, paths={}, labels={},
    )


def candidate(key: str, example: str, sample: int = 5, postings: int = 40) -> dict:
    return {"candidate_id": key, "example": example, "variants": [], "sample_postings": sample,
            "unique_postings": postings}


def test_hints_mark_known_items_and_denied_types():
    rows = [candidate("dagster", "Dagster"), candidate("airflow", "Airflow"),
            candidate("person", "Jane Kamau"), candidate("unknown", "Zzyzx"),
            candidate("compose", "Compose")]
    base_links = {"skill:airflow": {"status": "linked", "qid": "Q200"}}
    hints = candidate_hints(rows, snapshot(), base_links, CONFIG)
    assert hints["dagster"]["same_entity_as"] is None
    assert hints["dagster"]["denied"] is False
    assert hints["airflow"]["same_entity_as"] == "skill:airflow"
    assert hints["person"]["denied"] is True
    assert hints["compose"]["denied"] is False
    assert "unknown" not in hints


def test_triage_order_matches_the_model_rate_filter():
    rows = [candidate("a", "A", sample=1), candidate("b", "B", sample=9),
            candidate("c", "C", sample=9, postings=90), candidate("d", "D", sample=0)]
    ordered = triage_order(rows, sample_share=0.1, min_model_rate=0.2, max_candidates=2)
    assert [row["candidate_id"] for row in ordered] == ["c", "b"]


def test_audit_sample_is_deterministic_and_covers_every_stratum():
    rows = [decision(i, f"accept-{i}", "new") for i in range(100)]
    rows += [decision(100 + i, f"reject-{i}", "reject") for i in range(30)]
    rows.append(decision(500, "accept-1", "reject", reviewer="admin-1"))
    first = audit_sample("cycle", rows, ["left-1"])
    again = audit_sample("cycle", list(reversed(rows)), ["left-1"])
    assert first == again
    assert len(first["strata"]["auto_accepted"]) == AUDIT_MINIMUM
    assert len(first["strata"]["auto_rejected"]) == 20
    assert first["strata"]["left_for_review"] == ["left-1"]
    # A candidate a person already overrode is no longer an automatic decision.
    assert "accept-1" not in first["strata"]["auto_accepted"]
    assert first["population"] == {"auto_accepted": 99, "auto_rejected": 30,
                                   "left_for_review": 1}
    assert audit_sample("other", rows, [])["strata"]["auto_accepted"] != (
        first["strata"]["auto_accepted"])


def test_audit_outcomes_count_confirmations_and_overrides():
    rows = [decision(1, "a", "new"), decision(2, "b", "new"), decision(3, "c", "new"),
            decision(4, "r", "reject"),
            decision(10, "a", "new", reviewer="admin-1"),
            decision(11, "b", "alias", reviewer="admin-1", target="skill:airflow"),
            decision(12, "r", "reject", reviewer="admin-1"),
            decision(13, "left", "new", reviewer="admin-1")]
    sample = {"strata": {"auto_accepted": ["a", "b", "c"], "auto_rejected": ["r"],
                         "left_for_review": ["left", "other"]}}
    outcomes = audit_outcomes(sample, rows)
    accepted = outcomes["auto_accepted"]
    assert (accepted["confirmed"], accepted["overridden"], accepted["pending"]) == (1, 1, 1)
    assert accepted["precision"] == 0.5
    low, high = accepted["precision_wilson_95"]
    assert 0 < low < 0.5 < high < 1
    assert outcomes["auto_rejected"]["confirmed"] == 1
    assert outcomes["left_for_review"] == {"items": 2, "decided_by_a_person": 1}


def cycle_folder(tmp_path: Path) -> Path:
    folder = tmp_path / "vocabulary_cycles" / ("a" * 24)
    run = folder / "discovery" / "run1"
    run.mkdir(parents=True)
    ranked = [candidate("open:dagster", "Dagster"), candidate("open:noise", "Teams"),
              candidate("open:left", "Ray")]
    (run / "ranked.jsonl").write_text("".join(json.dumps(row) + "\n" for row in ranked))
    (run / "manifest.json").write_text(json.dumps({
        "identity": {"limit": None}, "ranked_sha256": sha256_file(run / "ranked.jsonl"),
        "scanned_postings": 100,
    }))
    base = tmp_path / "taxonomy.json"
    base.write_text(TechnologyVocabulary(version="local-skills/test", terms=[TechnologyTerm(
        id="skill:airflow", name="Apache Airflow", category="Data and AI", kind="tool",
        aliases=["Airflow"])]).model_dump_json())
    (folder / "cycle.json").write_text(json.dumps({
        "identity": {"base_taxonomy_version": "local-skills/test"},
        "base_taxonomy": str(base),
        "stages": {"discover": {"discovery_id": "run1", "at": "2026-10-25T10:00:00+00:00"}},
    }))
    (folder / "hints.json").write_text(json.dumps({"open:dagster": {"qid": "Q100"}}))
    (folder / "audit").mkdir()
    (folder / "audit" / "sample.json").write_text(json.dumps({
        "cycle_id": folder.name,
        "strata": {"left_for_review": ["open:left"], "auto_accepted": ["open:dagster"],
                   "auto_rejected": ["open:noise"]},
        "population": {"auto_accepted": 1, "auto_rejected": 1, "left_for_review": 1},
    }))
    return folder


def automatic_rows() -> list[MarketCandidateDecision]:
    accepted = decision(1, "open:dagster", "approve_new")
    accepted.discovery_id = "run1"
    rejected = decision(2, "open:noise", "reject")
    rejected.discovery_id = "run1"
    return [accepted, rejected]


def test_audit_queue_lists_every_stratum_with_its_evidence(tmp_path: Path):
    folder = cycle_folder(tmp_path)
    queue = audit_queue(folder, automatic_rows())
    by_id = {item["candidate_id"]: item for item in queue["items"]}
    assert by_id["open:dagster"]["stratum"] == "auto_accepted"
    assert by_id["open:dagster"]["wikidata"] == {"qid": "Q100"}
    assert by_id["open:dagster"]["automatic"]["decision"] == "approve_new"
    assert by_id["open:left"]["automatic"] is None
    assert queue["outcomes"]["auto_accepted"]["pending"] == 1
    assert queue["skill_targets"] == [
        {"id": "skill:airflow", "name": "Apache Airflow"},
        {"id": "skill:open:dagster", "name": "Open:Dagster (this cycle)"},
    ]
    assert cycle_summaries(folder.parent)[0]["audit"]["left_for_review"] == 1


def test_audit_confirms_or_changes_with_checks(tmp_path: Path):
    folder = cycle_folder(tmp_path)
    rows = automatic_rows()
    confirmed = audit_decision(folder, "open:dagster", None, rows, "admin-1")
    assert (confirmed.decision, confirmed.kind, confirmed.reviewer_user_id) == (
        "approve_new", "tool", "admin-1")
    assert confirmed.note.startswith("audit:")
    left = next(row for row in audit_queue(folder, rows)["items"]
                if row["candidate_id"] == "open:left")
    with pytest.raises(ValueError, match="Nothing to confirm"):
        audit_decision(folder, "open:left", None, rows, "admin-1")
    merge = DecisionInput(candidate_sha256=left["candidate_sha256"], decision="merge_alias",
                          target_skill_id="skill:open:dagster", note="same tool family")
    changed = audit_decision(folder, "open:left", merge, rows, "admin-1")
    assert (changed.decision, changed.target_skill_id) == ("merge_alias", "skill:open:dagster")
    with pytest.raises(ValueError, match="Merge target"):
        audit_decision(folder, "open:left", merge.model_copy(
            update={"target_skill_id": "skill:missing"}), rows, "admin-1")
    with pytest.raises(ValueError, match="kind and a category"):
        audit_decision(folder, "open:left", DecisionInput(
            candidate_sha256=left["candidate_sha256"], decision="approve_new",
            approved_name="Ray", note="distributed computing framework"), rows, "admin-1")
    with pytest.raises(ValueError, match="already tracked"):
        audit_decision(folder, "open:left", DecisionInput(
            candidate_sha256=left["candidate_sha256"], decision="approve_new",
            approved_name="airflow", note="duplicate"), rows, "admin-1",
            kind="tool", category="Data and AI")
    with pytest.raises(LookupError):
        audit_decision(folder, "open:unknown", None, rows, "admin-1")


async def test_audit_route_saves_one_row(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from fastapi import HTTPException

    from skillgap.api.routes import vocabulary

    folder = cycle_folder(tmp_path)
    monkeypatch.setattr(vocabulary.settings, "annotation_data_root", tmp_path / "data")
    (tmp_path / "data" / "processed").mkdir(parents=True)
    (tmp_path / "data" / "processed" / "vocabulary_cycles").symlink_to(folder.parent)

    async def rows(*_: object) -> list[MarketCandidateDecision]:
        return automatic_rows()

    monkeypatch.setattr(vocabulary, "cycle_decisions", rows)
    saved: list[MarketCandidateDecision] = []

    class Session:
        def add(self, row: MarketCandidateDecision) -> None:
            saved.append(row)

        async def commit(self) -> None:
            return None

    result = await vocabulary.cycle_audit_decide(
        folder.name, "open:noise", vocabulary.AuditInput(verdict="confirm"), "admin-1",
        Session())  # type: ignore[arg-type]
    assert result["decision"] == "reject" and len(saved) == 1
    with pytest.raises(HTTPException) as missing_decision:
        await vocabulary.cycle_audit_decide(
            folder.name, "open:noise", vocabulary.AuditInput(verdict="change"), "admin-1",
            Session())  # type: ignore[arg-type]
    assert missing_decision.value.status_code == 422
    with pytest.raises(HTTPException) as bad_id:
        await vocabulary.cycle_audit(  # type: ignore[arg-type]
            "../etc", "admin-1", Session())
    assert bad_id.value.status_code == 404
