"""One command for the automated vocabulary loop: harvest, discover, hint, triage, record, audit,
promote.

Each stage writes into `vocabulary_cycles/<cycle_id>/` and is skipped when its artifact already
exists, so a cycle resumes after an interruption or a daily token cap. Nothing changes the
student-facing figures: a promoted vocabulary is provisional until its audit sample is reviewed,
and figures change only after a full-corpus extraction with it.

  harvest   the fine-tuned GLiNER proposes skill spans in a stratified sample of postings
  discover  untracked spans are grouped and counted over the whole corpus
  hints     Wikidata items for the candidates' names (type, description, same entity)
  triage    Groq decides new / alias / reject with excerpts and hints (SEND=1 only)
  record    confident decisions are stored as provisional (WRITE=1 only)
  audit     a deterministic sample of automatic decisions for a person to confirm
  promote   a provisional vocabulary version from every recorded decision (WRITE=1 only)
"""

import argparse
import asyncio
import hashlib
import json
import sys
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select

from skillgap.annotation.taxonomy import TechnologyVocabulary
from skillgap.core.config import settings
from skillgap.database.models import MarketCandidateDecision
from skillgap.ingestion.manifest import sha256_file
from skillgap.market.candidate_review import DecisionInput, candidate_hash, load_discovery
from skillgap.market.cloud_eval import _wilson
from skillgap.market.corpus import digest_json, verified_corpus_manifest
from skillgap.market.silver_labels import load_excluded
from skillgap.market.vocabulary_expansion import common_words, discover, harvest
from skillgap.market.vocabulary_triage import (
    load_proposals,
    model_rate,
    plan_decisions,
    record,
    run_triage,
)
from skillgap.taxonomy import wikidata

CYCLE_VERSION = "vocabulary-cycle/v1"
AUDIT_SHARE = 0.2
AUDIT_MINIMUM = 30
AUDIT_REJECTIONS = 20
AUTO_REVIEWER = "groq-auto:"


def prior_candidate_ids(roots: list[Path]) -> set[str]:
    """Candidate IDs already held by earlier discovery runs (one complete run per root)."""
    ids: set[str] = set()
    for root in roots:
        ids.update(row["candidate_id"] for row in load_discovery(root)[2])
    return ids


def triage_order(ranked: list[dict[str, Any]], sample_share: float, min_model_rate: float,
                 max_candidates: int | None) -> list[dict[str, Any]]:
    """The same candidates, in the same order, that `run_triage` will send."""
    eligible = sorted(
        (row for row in ranked if model_rate(row, sample_share) >= min_model_rate),
        key=lambda row: (-row.get("sample_postings", 0), -row["unique_postings"]),
    )
    return eligible[:max_candidates] if max_candidates else eligible


def candidate_hints(
    candidates: list[dict[str, Any]],
    snapshot: wikidata.Snapshot,
    base_links: dict[str, dict[str, Any]],
    config: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    """Wikidata evidence per candidate: the linked item, its kind, and whether that item is
    already a vocabulary skill. Candidates whose every match is a person, company, work or name
    are marked denied."""
    entries = [wikidata.Entry(row["candidate_id"],
                              tuple(dict.fromkeys([row["example"], *row.get("variants", [])])))
               for row in candidates]
    links = wikidata.link_entries(entries, snapshot, config, {})
    by_qid = {link["qid"]: key for key, link in base_links.items()
              if link.get("qid") and link["status"] in {"linked", "override"}}
    deny = set(config["deny_roots"])
    hints: dict[str, dict[str, Any]] = {}
    for key, link in links.items():
        matched = [row["qid"] for row in link["candidates"]]
        denied = bool(matched) and all(snapshot.roots.get(item, set()) & deny for item in matched)
        if link["status"] == "linked" or denied:
            hints[key] = {
                "qid": link["qid"], "label": link["wikidata_label"],
                "description": link["description"], "kind_hint": link["kind_hint"],
                "same_entity_as": by_qid.get(link["qid"]) if link["qid"] else None,
                "denied": denied,
            }
    return hints


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True, default=str) + "\n",
                    encoding="utf-8")


def _order(cycle_id: str, candidate_id: str) -> str:
    return hashlib.sha256(f"{cycle_id}:{candidate_id}".encode()).hexdigest()


def audit_sample(
    cycle_id: str,
    decisions: list[MarketCandidateDecision],
    left_for_review: list[str],
) -> dict[str, Any]:
    """Every candidate left for a person, plus a hash-ordered sample of automatic decisions."""
    latest: dict[str, MarketCandidateDecision] = {}
    for row in sorted(decisions, key=lambda row: row.decision_id):
        latest[row.candidate_id] = row
    automatic = [row for row in latest.values() if row.reviewer_user_id.startswith(AUTO_REVIEWER)]
    accepted = sorted((row.candidate_id for row in automatic if row.decision != "reject"),
                      key=lambda key: _order(cycle_id, key))
    rejected = sorted((row.candidate_id for row in automatic if row.decision == "reject"),
                      key=lambda key: _order(cycle_id, key))
    size = max(AUDIT_MINIMUM, round(AUDIT_SHARE * len(accepted)))
    return {
        "cycle_id": cycle_id,
        "strata": {
            "left_for_review": sorted(left_for_review),
            "auto_accepted": accepted[:size],
            "auto_rejected": rejected[:AUDIT_REJECTIONS],
        },
        "population": {"auto_accepted": len(accepted), "auto_rejected": len(rejected),
                       "left_for_review": len(left_for_review)},
    }


def audit_outcomes(
    sample: dict[str, Any], decisions: list[MarketCandidateDecision]
) -> dict[str, Any]:
    """Confirmed when a person's later decision matches the automatic one; else overridden."""
    history: dict[str, list[MarketCandidateDecision]] = {}
    for row in sorted(decisions, key=lambda row: row.decision_id):
        history.setdefault(row.candidate_id, []).append(row)
    result: dict[str, Any] = {}
    for stratum in ("auto_accepted", "auto_rejected"):
        confirmed = overridden = pending = 0
        for key in sample["strata"][stratum]:
            rows = history.get(key, [])
            auto = next((row for row in rows if row.reviewer_user_id.startswith(AUTO_REVIEWER)),
                        None)
            human = [row for row in rows
                     if not row.reviewer_user_id.startswith(AUTO_REVIEWER)
                     and auto is not None and row.decision_id > auto.decision_id]
            if auto is None or not human:
                pending += 1
                continue
            last = human[-1]
            same = (last.decision, last.target_skill_id, last.approved_name, last.kind) == (
                auto.decision, auto.target_skill_id, auto.approved_name, auto.kind)
            confirmed += same
            overridden += not same
        reviewed = confirmed + overridden
        result[stratum] = {
            "sampled": len(sample["strata"][stratum]), "reviewed": reviewed,
            "confirmed": confirmed, "overridden": overridden, "pending": pending,
            "precision": round(confirmed / reviewed, 4) if reviewed else None,
            "precision_wilson_95": _wilson(confirmed, reviewed),
        }
    left = sample["strata"]["left_for_review"]
    result["left_for_review"] = {
        "items": len(left),
        "decided_by_a_person": sum(
            any(not row.reviewer_user_id.startswith(AUTO_REVIEWER) for row in history.get(key, []))
            for key in left
        ),
    }
    return result


async def _decisions(discovery_id: str) -> list[MarketCandidateDecision]:
    from skillgap.database.session import SessionFactory

    async with SessionFactory() as session:
        return list(await session.scalars(
            select(MarketCandidateDecision)
            .where(MarketCandidateDecision.discovery_id == discovery_id)
        ))


def run_cycle(
    *,
    corpus_dir: Path,
    exclude_sample_dirs: list[Path],
    base_taxonomy: Path,
    prior_roots: list[Path],
    silver_root: Path,
    onet_root: Path,
    output_root: Path,
    versions_root: Path,
    model_path: Path,
    count: int,
    seed: str,
    max_candidates: int | None = None,
    min_model_rate: float = 0.2,
    base_links: Path | None = None,
    send: bool = False,
    write: bool = False,
    token_budget: int | None = None,
    groq_request_fn: Callable[..., Any] | None = None,
    wikidata_request_fn: wikidata.RequestFn = wikidata.http_request,
    sleep_fn: Callable[[float], None] | None = None,
) -> dict[str, Any]:
    base = TechnologyVocabulary.model_validate_json(base_taxonomy.read_text(encoding="utf-8"))
    for root in prior_roots:
        state_path = root.parent / "cycle.json"
        if state_path.exists() and "promote" not in json.loads(
                state_path.read_text(encoding="utf-8"))["stages"]:
            raise ValueError(f"Only promoted cycles can be prior roots: {root.parent.name}")
    corpus = verified_corpus_manifest(corpus_dir)
    excluded = load_excluded(exclude_sample_dirs, corpus["corpus_id"])
    prior = prior_candidate_ids(prior_roots)
    weights = model_path / "pytorch_model.bin"
    identity = {
        "version": CYCLE_VERSION,
        "corpus_id": corpus["corpus_id"],
        "base_taxonomy_sha256": sha256_file(base_taxonomy),
        "base_taxonomy_version": base.version,
        "weights_sha256": sha256_file(weights) if weights.exists() else model_path.name,
        "count": count,
        "seed": seed,
        "prior_candidate_ids_sha256": digest_json(sorted(prior)),
        "excluded_sample_ids": sorted(excluded.sample_ids),
    }
    cycle_id = digest_json(identity)[:24]
    folder = output_root / cycle_id
    state_path = folder / "cycle.json"
    state: dict[str, Any] = (json.loads(state_path.read_text(encoding="utf-8"))
                             if state_path.exists() else {"identity": identity, "stages": {}})
    state["base_taxonomy"] = str(base_taxonomy.resolve())
    stages: dict[str, Any] = state["stages"]

    def done(stage: str, **details: Any) -> None:
        stages[stage] = {**details, "at": datetime.now(UTC).isoformat()}
        _write_json(state_path, state)

    harvest_dir = harvest(corpus_dir, exclude_sample_dirs, folder, count=count, seed=seed,
                          model_path=model_path)
    done("harvest", harvest_id=harvest_dir.name)
    discover(corpus_dir, exclude_sample_dirs, harvest_dir, silver_root,
                             onet_root, folder, vocabulary=base, exclude_candidate_ids=prior)
    discovery_root = folder / "discovery"
    discovery_id, discovery_manifest, ranked = load_discovery(discovery_root)
    harvested = json.loads((harvest_dir / "manifest.json").read_text())["selected"]
    sample_share = harvested / max(discovery_manifest["scanned_postings"], 1)
    done("discover", discovery_id=discovery_id, candidates=len(ranked),
         sample_share=round(sample_share, 6))

    selected = triage_order(ranked, sample_share, min_model_rate, max_candidates)
    snapshot_dir = wikidata.fetch_snapshot(
        [wikidata.Entry(row["candidate_id"],
                        tuple(dict.fromkeys([row["example"], *row.get("variants", [])])))
         for row in selected],
        folder / "wikidata", request_fn=wikidata_request_fn, sleep_fn=sleep_fn or time.sleep,
    )
    links = json.loads((base_links / "links.json").read_text()) if base_links else {}
    hints = candidate_hints(selected, wikidata.load_snapshot(snapshot_dir), links,
                            wikidata.load_config())
    _write_json(folder / "hints.json", hints)
    done("hints", snapshot_id=snapshot_dir.name, hinted=len(hints),
         same_entity=sum(bool(row["same_entity_as"]) for row in hints.values()),
         base_links=str(base_links) if base_links else None)

    options: dict[str, Any] = {"send": send, "max_candidates": max_candidates,
                               "min_model_rate": min_model_rate, "sample_share": sample_share,
                               "hints": hints}
    if token_budget is not None:
        options["token_budget"] = token_budget
    if groq_request_fn is not None:
        options["request_fn"] = groq_request_fn
    if sleep_fn is not None:
        options["sleep_fn"] = sleep_fn
    triage = run_triage(discovery_root, folder / "triage", base, **options)
    done("triage", **{key: value for key, value in triage.items() if key != "decisions"},
         decisions=triage.get("decisions"))
    triage_dir = folder / "triage" / triage["plan_id"]
    result: dict[str, Any] = {"cycle_id": cycle_id, "folder": str(folder), "stages": stages}
    if not (send and (triage_dir / "plan.json").exists()):
        result["next"] = "Rerun with SEND=1 to triage, then WRITE=1 to record and promote."
        return result

    recorded = asyncio.run(record(discovery_root, triage_dir, base, write=write, hints=hints))
    done("record", **{key: value for key, value in recorded.items() if key != "examples"})
    decisions = asyncio.run(_decisions(discovery_id))
    proposals = load_proposals(triage_dir)
    planned, _ = plan_decisions(ranked, proposals, base, set(), common_words(), hints)
    planned_ids = {candidate["candidate_id"] for candidate, _, _ in planned}
    left = [key for key in proposals if key not in planned_ids]
    sample = audit_sample(cycle_id, decisions, left)
    _write_json(folder / "audit" / "sample.json", sample)
    done("audit", **sample["population"])
    if write:
        from skillgap.market.candidate_promotion import promote

        promoted = asyncio.run(promote([*prior_roots, discovery_root], versions_root))
        done("promote", vocabulary=str(promoted), status="provisional until the audit is done")
    result["stages"] = stages
    return result


def cycle_summaries(root: Path) -> list[dict[str, Any]]:
    """Cycles under the data root, newest first, with their stages and audit population."""
    rows = []
    for path in root.glob("*/cycle.json"):
        state = json.loads(path.read_text(encoding="utf-8"))
        sample_path = path.parent / "audit" / "sample.json"
        sample = (json.loads(sample_path.read_text(encoding="utf-8"))
                  if sample_path.exists() else None)
        rows.append({
            "cycle_id": path.parent.name,
            "base_taxonomy_version": state["identity"]["base_taxonomy_version"],
            "stages": state["stages"],
            "audit": sample["population"] if sample else None,
        })
    return sorted(rows, key=lambda row: max(
        (stage["at"] for stage in row["stages"].values()), default=""), reverse=True)


def _decision_view(row: MarketCandidateDecision | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {"decision": row.decision, "target_skill_id": row.target_skill_id,
            "approved_name": row.approved_name, "kind": row.kind, "category": row.category,
            "note": row.note, "reviewer_user_id": row.reviewer_user_id,
            "reviewed_at": row.reviewed_at.isoformat()}


def audit_queue(folder: Path, decisions: list[MarketCandidateDecision]) -> dict[str, Any]:
    """Every sampled candidate with its evidence, the automatic decision and any audit."""
    sample = json.loads((folder / "audit" / "sample.json").read_text(encoding="utf-8"))
    hints_path = folder / "hints.json"
    hints = json.loads(hints_path.read_text(encoding="utf-8")) if hints_path.exists() else {}
    _, _, ranked = load_discovery(folder / "discovery")
    candidates = {row["candidate_id"]: row for row in ranked}
    history: dict[str, list[MarketCandidateDecision]] = {}
    for row in sorted(decisions, key=lambda row: row.decision_id):
        history.setdefault(row.candidate_id, []).append(row)
    items = []
    for stratum, keys in sample["strata"].items():
        for key in keys:
            rows = history.get(key, [])
            automatic = next((row for row in rows
                              if row.reviewer_user_id.startswith(AUTO_REVIEWER)), None)
            people = [row for row in rows if not row.reviewer_user_id.startswith(AUTO_REVIEWER)]
            candidate = candidates[key]
            items.append({
                "candidate_id": key, "stratum": stratum,
                "example": candidate["example"], "variants": candidate.get("variants", []),
                "unique_postings": candidate["unique_postings"],
                "evidence": candidate.get("evidence", [])[:3],
                "candidate_sha256": candidate_hash(candidate),
                "wikidata": hints.get(key),
                "automatic": _decision_view(automatic),
                "audit": _decision_view(people[-1] if people else None),
            })
    state = json.loads((folder / "cycle.json").read_text(encoding="utf-8"))
    base = TechnologyVocabulary.model_validate_json(
        Path(state["base_taxonomy"]).read_text(encoding="utf-8"))
    latest = {row.candidate_id: row for row in sorted(decisions, key=lambda row: row.decision_id)}
    targets = [{"id": term.id, "name": term.name} for term in base.terms] + [
        {"id": "skill:" + key, "name": f"{row.approved_name} (this cycle)"}
        for key, row in latest.items() if row.decision == "approve_new" and row.approved_name]
    return {"cycle_id": folder.name, "items": items,
            "outcomes": audit_outcomes(sample, decisions),
            "skill_targets": sorted(targets, key=lambda row: row["name"].casefold())}


def audit_decision(
    folder: Path,
    candidate_id: str,
    payload: DecisionInput | None,
    decisions: list[MarketCandidateDecision],
    reviewer: str,
    *,
    kind: str | None = None,
    category: str | None = None,
) -> MarketCandidateDecision:
    """A person's audit verdict as a new decision row: the automatic one repeated (confirm), or
    a different decision (change). Promotion reads the latest row, so either takes effect the
    next time the vocabulary is promoted."""
    sample = json.loads((folder / "audit" / "sample.json").read_text(encoding="utf-8"))
    if not any(candidate_id in keys for keys in sample["strata"].values()):
        raise LookupError("Candidate is not in this cycle's audit sample")
    discovery_id, _, ranked = load_discovery(folder / "discovery")
    candidate = next(row for row in ranked if row["candidate_id"] == candidate_id)
    automatic = next((row for row in sorted(decisions, key=lambda row: row.decision_id)
                      if row.candidate_id == candidate_id
                      and row.reviewer_user_id.startswith(AUTO_REVIEWER)), None)
    now = datetime.now(UTC)
    if payload is None:
        if automatic is None:
            raise ValueError("Nothing to confirm: this candidate has no automatic decision")
        return MarketCandidateDecision(
            discovery_id=discovery_id, candidate_id=candidate_id,
            candidate_sha256=automatic.candidate_sha256, decision=automatic.decision,
            target_skill_id=automatic.target_skill_id, approved_name=automatic.approved_name,
            note="audit: confirmed the automatic decision", reviewer_user_id=reviewer,
            reviewed_at=now, kind=automatic.kind, category=automatic.category,
            match_case=automatic.match_case,
        )
    if candidate_hash(candidate) != payload.candidate_sha256:
        raise ValueError("Candidate evidence has changed; refresh before deciding")
    state = json.loads((folder / "cycle.json").read_text(encoding="utf-8"))
    base = TechnologyVocabulary.model_validate_json(
        Path(state["base_taxonomy"]).read_text(encoding="utf-8"))
    latest = {row.candidate_id: row for row in sorted(decisions, key=lambda row: row.decision_id)}
    targets = {term.id for term in base.terms} | {
        "skill:" + key for key, row in latest.items() if row.decision == "approve_new"}
    labels = {" ".join(label.split()).casefold()
              for term in base.terms for label in (term.name, *term.aliases)}
    if payload.decision == "merge_alias" and payload.target_skill_id not in targets:
        raise ValueError("Merge target is neither a vocabulary skill nor approved in this cycle")
    name = None
    if payload.decision == "approve_new":
        name = (payload.approved_name or str(candidate["example"])).strip()
        if name.casefold() in labels:
            raise ValueError("That name is already tracked; merge it as an alias instead")
        kind = kind or (automatic.kind if automatic else None)
        category = category or (automatic.category if automatic else None)
        if kind is None or category is None:
            raise ValueError("A new skill needs a kind and a category")
    return MarketCandidateDecision(
        discovery_id=discovery_id, candidate_id=candidate_id,
        candidate_sha256=payload.candidate_sha256, decision=payload.decision,
        target_skill_id=payload.target_skill_id, approved_name=name,
        note=f"audit: {payload.note.strip()}"[:500], reviewer_user_id=reviewer, reviewed_at=now,
        kind=kind if payload.decision == "approve_new" else None,
        category=category if payload.decision == "approve_new" else None,
        match_case=bool(automatic and automatic.match_case
                        and payload.decision == "approve_new"),
    )


async def cycle_decisions(session: Any, folder: Path) -> list[MarketCandidateDecision]:
    state = json.loads((folder / "cycle.json").read_text(encoding="utf-8"))
    return list(await session.scalars(
        select(MarketCandidateDecision)
        .where(MarketCandidateDecision.discovery_id == state["stages"]["discover"]["discovery_id"])
    ))


def audit_report(folder: Path) -> dict[str, Any]:
    sample = json.loads((folder / "audit" / "sample.json").read_text(encoding="utf-8"))
    state = json.loads((folder / "cycle.json").read_text(encoding="utf-8"))
    decisions = asyncio.run(_decisions(state["stages"]["discover"]["discovery_id"]))
    return {"cycle_id": sample["cycle_id"], **audit_outcomes(sample, decisions)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    cycle = commands.add_parser("run")
    cycle.add_argument("--corpus", type=Path, required=True)
    cycle.add_argument("--exclude-sample-dir", type=Path, action="append", default=[])
    cycle.add_argument("--base-taxonomy", type=Path, required=True)
    cycle.add_argument("--prior-root", type=Path, action="append", default=[])
    cycle.add_argument("--silver-root", type=Path, required=True)
    cycle.add_argument("--onet-root", type=Path, required=True)
    cycle.add_argument("--output-root", type=Path, required=True)
    cycle.add_argument("--versions-root", type=Path, required=True)
    cycle.add_argument("--model-path", type=Path, required=True)
    cycle.add_argument("--base-links", type=Path)
    cycle.add_argument("--count", type=int, default=2000)
    cycle.add_argument("--seed", default="vocabulary-cycle-1")
    cycle.add_argument("--max-candidates", type=int)
    cycle.add_argument("--min-model-rate", type=float, default=0.2)
    cycle.add_argument("--token-budget", type=int)
    cycle.add_argument("--send", action="store_true")
    cycle.add_argument("--write", action="store_true")
    report = commands.add_parser("audit-report")
    report.add_argument("--cycle", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.command == "run":
            if args.write and settings.skill_taxonomy_file is not None:
                raise ValueError("Unset SKILL_TAXONOMY_FILE so promotion can build a snapshot")
            result = run_cycle(
                corpus_dir=args.corpus, exclude_sample_dirs=args.exclude_sample_dir,
                base_taxonomy=args.base_taxonomy, prior_roots=args.prior_root,
                silver_root=args.silver_root, onet_root=args.onet_root,
                output_root=args.output_root, versions_root=args.versions_root,
                model_path=args.model_path, count=args.count, seed=args.seed,
                max_candidates=args.max_candidates, min_model_rate=args.min_model_rate,
                base_links=args.base_links, send=args.send, write=args.write,
                token_budget=args.token_budget,
            )
        else:
            result = audit_report(args.cycle)
    except (OSError, ValueError) as error:
        print(f"Vocabulary cycle failed: {error}", file=sys.stderr)
        raise SystemExit(2) from error
    print(json.dumps(result, indent=2, default=str))


if __name__ == "__main__":
    main()
