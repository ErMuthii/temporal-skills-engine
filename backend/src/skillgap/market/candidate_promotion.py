"""Build an immutable taxonomy snapshot from human-reviewed O*NET decisions."""

import argparse
import asyncio
import hashlib
import json
from pathlib import Path
from typing import Any

from sqlalchemy import select

from skillgap.annotation.taxonomy import TechnologyTerm, TechnologyVocabulary
from skillgap.core.config import settings
from skillgap.database.models import MarketCandidateDecision
from skillgap.database.session import SessionFactory
from skillgap.ingestion.manifest import sha256_file
from skillgap.market.candidate_review import candidate_hash, load_discovery
from skillgap.market.corpus import digest_json

BASE_VOCABULARY = Path(__file__).resolve().parents[1] / "annotation/skill_taxonomy.json"


def _label(value: str) -> str:
    return " ".join(value.split()).casefold()


def build_vocabulary(
    base: TechnologyVocabulary,
    candidates: list[dict[str, Any]],
    decisions: list[MarketCandidateDecision],
    discovery_id: str,
) -> tuple[TechnologyVocabulary, dict[str, Any]]:
    """Validate the latest audited decision for each term; never edit the base file."""
    indexed = {row["candidate_id"]: row for row in candidates}
    latest = {row.candidate_id: row for row in sorted(decisions, key=lambda row: row.decision_id)}
    if not latest:
        raise ValueError("No reviewed candidates are available for promotion")
    terms = {term.id: term.model_copy(deep=True) for term in base.terms}
    labels = {
        _label(label): term.id
        for term in terms.values()
        for label in (term.name, *term.aliases)
    }
    additions = aliases = rejections = 0
    decision_snapshot: list[dict[str, Any]] = []
    for candidate_id, decision in sorted(latest.items()):
        candidate = indexed.get(candidate_id)
        if candidate is None or candidate_hash(candidate) != decision.candidate_sha256:
            raise ValueError(f"Candidate evidence changed: {candidate_id}")
        if decision.discovery_id != discovery_id:
            raise ValueError("Decision belongs to another discovery run")
        if not decision.note.strip() or len(decision.note.strip()) < 3:
            raise ValueError("Decision has no review reason")
        name = (decision.approved_name or candidate["example"]).strip()
        if decision.decision == "approve_new":
            if decision.target_skill_id is not None or len(name) < 2:
                raise ValueError("Invalid new-skill decision")
            skill_id = "skill:" + candidate_id
            if (
                skill_id in terms
                or _label(name) in labels
                or _label(candidate["example"]) in labels
            ):
                raise ValueError(f"Conflicting approved skill: {name}")
            category = ("O*NET model-assisted provisional"
                        if decision.note.startswith("Groq name-only ")
                        else "O*NET reviewed software")
            term = TechnologyTerm(id=skill_id, name=name, category=category, aliases=[])
            if _label(name) != _label(candidate["example"]):
                term.aliases.append(candidate["example"])
            terms[term.id] = term
            for label in (term.name, *term.aliases):
                labels[_label(label)] = term.id
            additions += 1
        elif decision.decision == "merge_alias":
            target = terms.get(decision.target_skill_id or "")
            alias = candidate["example"].strip()
            if target is None or decision.approved_name is not None:
                raise ValueError("Merge target is not in the taxonomy")
            if _label(alias) in labels:
                raise ValueError(f"Conflicting alias: {alias}")
            target.aliases.append(alias)
            labels[_label(alias)] = target.id
            aliases += 1
        elif decision.decision == "reject":
            if decision.target_skill_id is not None or decision.approved_name is not None:
                raise ValueError("Invalid rejection decision")
            rejections += 1
        else:
            raise ValueError("Unknown decision")
        decision_snapshot.append({
            "candidate_id": candidate_id,
            "candidate_sha256": decision.candidate_sha256,
            "decision": decision.decision,
            "target_skill_id": decision.target_skill_id,
            "approved_name": decision.approved_name,
            "note": decision.note,
            "reviewer_user_id": decision.reviewer_user_id,
            "reviewed_at": decision.reviewed_at.isoformat(),
            "decision_id": decision.decision_id,
        })
    if not additions and not aliases:
        raise ValueError("There are no approved additions or aliases to promote")
    identity = {
        "base_version": base.version,
        "base_sha256": sha256_file(BASE_VOCABULARY),
        "discovery_id": discovery_id,
        "decisions": decision_snapshot,
    }
    version = "local-skills/v4-onet31-" + digest_json(identity)[:12]
    vocabulary = TechnologyVocabulary(
        version=version, terms=sorted(terms.values(), key=lambda term: term.name.casefold())
    )
    return vocabulary, {
        "identity": identity,
        "counts": {"approved_new": additions, "merged_aliases": aliases,
                   "rejected": rejections, "total_terms": len(vocabulary.terms)},
    }


async def promote(discovery_root: Path, output_root: Path, discovery_id: str | None) -> Path:
    run_id, _, candidates = load_discovery(discovery_root, discovery_id)
    if settings.skill_taxonomy_file is not None:
        raise ValueError("Unset SKILL_TAXONOMY_FILE while building a new snapshot")
    base = TechnologyVocabulary.model_validate_json(BASE_VOCABULARY.read_text(encoding="utf-8"))
    async with SessionFactory() as session:
        rows = list(await session.scalars(
            select(MarketCandidateDecision)
            .where(MarketCandidateDecision.discovery_id == run_id)
            .order_by(MarketCandidateDecision.decision_id)
        ))
    vocabulary, manifest = build_vocabulary(base, candidates, rows, run_id)
    identity_hash = hashlib.sha256(
        json.dumps(manifest["identity"], sort_keys=True).encode()
    ).hexdigest()
    folder = output_root / identity_hash
    path = folder / "taxonomy.json"
    serialized = vocabulary.model_dump_json(indent=2) + "\n"
    expected = hashlib.sha256(serialized.encode()).hexdigest()
    if folder.exists():
        if not path.exists() or sha256_file(path) != expected:
            raise ValueError("Existing taxonomy snapshot differs; refusing to overwrite")
        return folder
    folder.mkdir(parents=True)
    path.write_text(serialized, encoding="utf-8")
    (folder / "manifest.json").write_text(
        json.dumps({**manifest, "taxonomy_version": vocabulary.version,
                    "taxonomy_sha256": expected}, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return folder


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--discovery-root", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--discovery-id")
    args = parser.parse_args()
    folder = asyncio.run(promote(args.discovery_root, args.output_root, args.discovery_id))
    print(f"Reviewed taxonomy snapshot: {folder}")
    print("No market extraction or trend publication has been changed.")


if __name__ == "__main__":
    main()
