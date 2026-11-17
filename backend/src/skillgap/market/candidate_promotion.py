"""Build an immutable taxonomy snapshot from human-reviewed O*NET decisions."""

import argparse
import asyncio
import hashlib
import json
from collections.abc import Collection
from pathlib import Path
from typing import Any, cast

from sqlalchemy import select

from skillgap.annotation.taxonomy import (
    SKILL_KINDS,
    SkillKind,
    TechnologyTerm,
    TechnologyVocabulary,
)
from skillgap.core.config import settings
from skillgap.database.models import MarketCandidateDecision
from skillgap.database.session import SessionFactory
from skillgap.ingestion.manifest import sha256_file
from skillgap.market.candidate_review import candidate_hash, load_discovery
from skillgap.market.corpus import digest_json

BASE_VOCABULARY = Path(__file__).resolve().parents[1] / "annotation/skill_taxonomy.json"
PROMOTED_KINDS = Path(__file__).resolve().parents[1] / "annotation/promoted_skill_kinds.json"


def _label(value: str) -> str:
    return " ".join(value.split()).casefold()


def load_kinds(path: Path = PROMOTED_KINDS) -> dict[str, dict[str, str]]:
    kinds: dict[str, dict[str, str]] = json.loads(path.read_text(encoding="utf-8"))["kinds"]
    for candidate_id, row in kinds.items():
        if row.get("kind") not in SKILL_KINDS:
            raise ValueError(f"Unknown kind for {candidate_id}")
    return kinds


def build_vocabulary(
    base: TechnologyVocabulary,
    candidates: list[dict[str, Any]],
    decisions: list[MarketCandidateDecision],
    discovery_id: str | Collection[str],
    kinds: dict[str, dict[str, str]] | None = None,
) -> tuple[TechnologyVocabulary, dict[str, Any]]:
    """Validate the latest audited decision for each term; never edit the base file.

    Decisions may span several discovery runs (O*NET, open vocabulary). New skills are added
    before merges, so an alias can point at a skill approved in the same promotion. Once the
    base is classified, every new skill needs a kind: recorded on its decision, or reviewed in
    the kinds file under a matching name.
    """
    run_ids = {discovery_id} if isinstance(discovery_id, str) else set(discovery_id)
    classified = any(term.kind is not None for term in base.terms)
    kinds = kinds or {}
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
    promoted_kinds: dict[str, str] = {}
    snapshot: dict[str, dict[str, Any]] = {}
    ordered = sorted(latest.items(), key=lambda item: (item[1].decision == "merge_alias", item[0]))
    for candidate_id, decision in ordered:
        candidate = indexed.get(candidate_id)
        if candidate is None or candidate_hash(candidate) != decision.candidate_sha256:
            raise ValueError(f"Candidate evidence changed: {candidate_id}")
        if decision.discovery_id not in run_ids:
            raise ValueError("Decision belongs to another discovery run")
        if not decision.note.strip() or len(decision.note.strip()) < 3:
            raise ValueError("Decision has no review reason")
        name = (decision.approved_name or candidate["example"]).strip()
        variants = [candidate["example"], *candidate.get("variants", [])]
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
            category = decision.category or (
                "O*NET model-assisted provisional"
                if decision.note.startswith("Groq name-only ")
                else "O*NET reviewed software"
            )
            kind: SkillKind | None = None
            if decision.kind is not None:
                kind = cast(SkillKind, decision.kind)
            elif classified:
                reviewed = kinds.get(candidate_id)
                if reviewed is None or _label(reviewed["name"]) != _label(name):
                    raise ValueError(f"No reviewed kind for approved skill: {name}")
                kind = cast(SkillKind, reviewed["kind"])
            if kind is not None and kind not in SKILL_KINDS:
                raise ValueError(f"Unknown kind for approved skill: {name}")
            term = TechnologyTerm(
                id=skill_id, name=name, category=category, kind=kind, aliases=[],
                match_case=bool(decision.match_case),
            )
            for variant in variants:
                if _label(variant) not in labels and _label(variant) != _label(name) and all(
                    _label(variant) != _label(alias) for alias in term.aliases
                ):
                    term.aliases.append(variant)
            terms[term.id] = term
            for label in (term.name, *term.aliases):
                labels[_label(label)] = term.id
            if kind is not None:
                promoted_kinds[candidate_id] = kind
            additions += 1
        elif decision.decision == "merge_alias":
            target = terms.get(decision.target_skill_id or "")
            if target is None or decision.approved_name is not None:
                raise ValueError("Merge target is not in the taxonomy")
            fresh = []
            for variant in variants:
                if _label(variant) not in labels:
                    fresh.append(variant.strip())
                    labels[_label(variant)] = target.id
            if not fresh:
                raise ValueError(f"Conflicting alias: {candidate['example']}")
            target.aliases.extend(fresh)
            aliases += 1
        elif decision.decision == "reject":
            if decision.target_skill_id is not None or decision.approved_name is not None:
                raise ValueError("Invalid rejection decision")
            rejections += 1
        else:
            raise ValueError("Unknown decision")
        snapshot[candidate_id] = {
            "candidate_id": candidate_id,
            "candidate_sha256": decision.candidate_sha256,
            "decision": decision.decision,
            "target_skill_id": decision.target_skill_id,
            "approved_name": decision.approved_name,
            "note": decision.note,
            "reviewer_user_id": decision.reviewer_user_id,
            "reviewed_at": decision.reviewed_at.isoformat(),
            "decision_id": decision.decision_id,
            **({"discovery_id": decision.discovery_id} if len(run_ids) > 1 else {}),
            **({"category": decision.category} if decision.category else {}),
            **({"match_case": True} if decision.match_case else {}),
        }
    if not additions and not aliases:
        raise ValueError("There are no approved additions or aliases to promote")
    identity: dict[str, Any] = {
        "base_version": base.version,
        "base_sha256": sha256_file(BASE_VOCABULARY),
        "discovery_id": next(iter(run_ids)) if len(run_ids) == 1 else sorted(run_ids),
        "decisions": [snapshot[key] for key in sorted(snapshot)],
    }
    if classified:
        identity["kinds"] = dict(sorted(promoted_kinds.items()))
    version = f"{base.version}-reviewed-" + digest_json(identity)[:12]
    vocabulary = TechnologyVocabulary(
        version=version, terms=sorted(terms.values(), key=lambda term: term.name.casefold())
    )
    return vocabulary, {
        "identity": identity,
        "counts": {"approved_new": additions, "merged_aliases": aliases,
                   "rejected": rejections, "total_terms": len(vocabulary.terms)},
    }


async def promote(discovery_roots: list[Path], output_root: Path) -> Path:
    if settings.skill_taxonomy_file is not None:
        raise ValueError("Unset SKILL_TAXONOMY_FILE while building a new snapshot")
    run_ids: list[str] = []
    candidates: list[dict[str, Any]] = []
    for root in discovery_roots:
        run_id, _, found = load_discovery(root)
        run_ids.append(run_id)
        candidates.extend(found)
    if len({row["candidate_id"] for row in candidates}) != len(candidates):
        raise ValueError("Discovery runs share candidate IDs")
    base = TechnologyVocabulary.model_validate_json(BASE_VOCABULARY.read_text(encoding="utf-8"))
    async with SessionFactory() as session:
        rows = list(await session.scalars(
            select(MarketCandidateDecision)
            .where(MarketCandidateDecision.discovery_id.in_(run_ids))
            .order_by(MarketCandidateDecision.decision_id)
        ))
    vocabulary, manifest = build_vocabulary(base, candidates, rows, run_ids, load_kinds())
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
    parser.add_argument(
        "--discovery-root", type=Path, required=True, action="append",
        help="Repeat for each discovery source; each root holds one complete run",
    )
    parser.add_argument("--output-root", type=Path, required=True)
    args = parser.parse_args()
    folder = asyncio.run(promote(args.discovery_root, args.output_root))
    print(f"Reviewed taxonomy snapshot: {folder}")
    print("No market extraction or trend publication has been changed.")


if __name__ == "__main__":
    main()
