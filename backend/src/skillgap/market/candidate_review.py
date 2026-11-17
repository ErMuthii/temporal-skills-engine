"""Read pinned literal proposals and validate audited administrator decisions."""

import hashlib
import json
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from skillgap.annotation.taxonomy import TECHNOLOGY_TERMS
from skillgap.ingestion.manifest import sha256_file
from skillgap.market.corpus import digest_json

NAME_ONLY_TRIAGE_VERSION = "onet-candidate-triage/v3-name-only"


class DecisionInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    candidate_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    decision: Literal["approve_new", "merge_alias", "reject"]
    target_skill_id: str | None = None
    approved_name: str | None = Field(default=None, min_length=2, max_length=200)
    note: str = Field(min_length=3, max_length=500)

    @model_validator(mode="after")
    def valid_shape(self) -> "DecisionInput":
        if self.decision == "merge_alias" and (
            not self.target_skill_id or self.approved_name is not None
        ):
            raise ValueError("A merge requires a target skill ID and no new canonical name")
        if self.decision == "approve_new" and self.target_skill_id is not None:
            raise ValueError("A new skill cannot have a merge target")
        if self.decision == "reject" and (
            self.target_skill_id is not None or self.approved_name is not None
        ):
            raise ValueError("A rejection cannot set a name or merge target")
        if not self.note.strip():
            raise ValueError("Add a short review reason")
        return self


def candidate_hash(candidate: dict[str, Any]) -> str:
    canonical = json.dumps(candidate, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(canonical.encode()).hexdigest()


def load_discovery(
    root: Path, chosen_id: str | None = None
) -> tuple[str, dict[str, Any], list[dict[str, Any]]]:
    """Select one complete scan, failing rather than guessing between versions."""
    paths = sorted(root.glob("*/manifest.json"))
    full: list[tuple[Path, dict[str, Any]]] = []
    for path in paths:
        manifest = json.loads(path.read_text(encoding="utf-8"))
        identity = manifest.get("identity", {})
        if identity.get("limit") is None and (
            chosen_id is None or path.parent.name == chosen_id
        ):
            full.append((path, manifest))
    if len(full) != 1:
        raise ValueError(
            "Expected one complete candidate discovery run; configure CANDIDATE_DISCOVERY_ID"
        )
    manifest_path, manifest = full[0]
    ranked_path = manifest_path.parent / "ranked.jsonl"
    if sha256_file(ranked_path) != manifest.get("ranked_sha256"):
        raise ValueError("Candidate discovery checksum mismatch")
    with ranked_path.open(encoding="utf-8") as handle:
        candidates = [json.loads(line) for line in handle if line.strip()]
    if len({row["candidate_id"] for row in candidates}) != len(candidates):
        raise ValueError("Duplicate candidate IDs in discovery artifact")
    return manifest_path.parent.name, manifest, candidates


def validate_decision(candidate: dict[str, Any], payload: DecisionInput) -> str | None:
    """Return the final canonical name for new terms; never change the live taxonomy here."""
    if candidate_hash(candidate) != payload.candidate_sha256:
        raise ValueError("Candidate evidence has changed; refresh before deciding")
    existing_labels = {
        " ".join(label.split()).casefold()
        for term in TECHNOLOGY_TERMS
        for label in (term.name, *term.aliases)
    }
    if payload.decision == "merge_alias":
        if payload.target_skill_id not in {term.id for term in TECHNOLOGY_TERMS}:
            raise ValueError("Merge target is not in the active taxonomy")
        if " ".join(str(candidate["example"]).split()).casefold() in existing_labels:
            raise ValueError("Candidate already matches an active name or alias")
        return None
    if payload.decision == "approve_new":
        name = (payload.approved_name or str(candidate["example"])).strip()
        if len(name) < 2 or name.casefold() in existing_labels:
            raise ValueError("New canonical name is invalid or already tracked")
        return name
    return None


def _existing_alias_target(example: str) -> tuple[str | None, bool]:
    """Resolve only exact names after conservative vendor/descriptor removal."""
    labels = {
        " ".join(label.split()).casefold(): term.id
        for term in TECHNOLOGY_TERMS for label in (term.name, *term.aliases)
    }
    original = " ".join(example.split()).casefold()
    variants = {original}
    prefixes = ("microsoft ", "atlassian ", "oracle ", "amazon ", "google ",
                "apache ", "ibm ", "adobe ", "red hat ")
    suffixes = (" ci", " framework", " software")
    for variant in list(variants):
        variants.update(variant[len(prefix):] for prefix in prefixes
                        if variant.startswith(prefix))
    for variant in list(variants):
        variants.update(variant[:-len(suffix)] for suffix in suffixes
                        if variant.endswith(suffix))
    targets = {labels[variant] for variant in variants - {original} if variant in labels}
    if len(targets) > 1:
        return None, True
    return next(iter(targets), None), False


def build_name_only_bulk_plan(
    discovery_id: str,
    ranked: list[dict[str, Any]],
    suggestions: dict[str, dict[str, Any]],
    reviewed_ids: set[str],
    *,
    min_postings: int,
    limit: int,
    reserved_names: set[str] | None = None,
) -> dict[str, Any]:
    """Plan bounded bulk decisions from high-confidence v3 names, without writing them."""
    if min_postings < 1 or not 1 <= limit <= 200:
        raise ValueError("Bulk plan requires min_postings >=1 and limit 1–200")
    planned: list[dict[str, Any]] = []
    planned_names = {" ".join(name.split()).casefold() for name in (reserved_names or set())}
    tracked_names = {
        " ".join(label.split()).casefold()
        for term in TECHNOLOGY_TERMS for label in (term.name, *term.aliases)
    }
    # Name-only calibration caught footer/compliance matches and homonyms needing context.
    quarantined_names = {
        "e-verify", "icims", "scheme", "chef", "puppet", "ada", "forth", "shiny",
        "paypal", "compilers", "object-oriented programming languages",
        "version control software", "software libraries", "database software",
        "network management software", "code libraries", "google drive", "dropbox",
        "microsoft sharepoint", "loom", "google ads", "salesforce marketing cloud",
        "figma", "canva",
    }
    context_required_categories = {
        "Human resources software", "Word processing software",
        "Document management software", "Medical software", "Accounting software",
        "Point of sale POS software", "Instant messaging software",
        "Video conferencing software", "Social networking software",
        "Inventory management software", "Computer based training software",
    }
    for candidate in ranked:
        candidate_id = candidate["candidate_id"]
        proposal = suggestions.get(candidate_id)
        elements = candidate.get("elements", [])
        if (candidate["unique_postings"] < min_postings or candidate_id in reviewed_ids
                or proposal is None
                or proposal.get("version") != NAME_ONLY_TRIAGE_VERSION
                or proposal.get("confidence") != "high"
                or " ".join(candidate["example"].split()).casefold() in tracked_names
                or candidate["example"].casefold() in quarantined_names
                or (elements and all(element["name"] in context_required_categories
                                     for element in elements))
                or proposal.get("decision") not in {"approve_new", "reject"}):
            continue
        note = (
            f"Groq name-only {proposal['label']} proposal; admin bulk-confirmed without "
            f"job-context verification. Model reason: {proposal['reason']}"
        )[:500]
        alias_target, ambiguous_alias = _existing_alias_target(candidate["example"])
        if ambiguous_alias:
            continue
        decision_kind = ("merge_alias" if proposal["decision"] == "approve_new" and alias_target
                         else proposal["decision"])
        try:
            payload = DecisionInput.model_validate({
                "candidate_sha256": candidate_hash(candidate), "decision": decision_kind,
                "target_skill_id": alias_target if decision_kind == "merge_alias" else None,
                "approved_name": (
                    candidate["example"] if decision_kind == "approve_new" else None
                ),
                "note": note,
            })
            validate_decision(candidate, payload)
        except ValueError:
            continue
        normalized_name = " ".join(candidate["example"].split()).casefold()
        if payload.decision == "approve_new" and normalized_name in planned_names:
            continue
        if payload.decision == "approve_new":
            planned_names.add(normalized_name)
        planned.append({
            "candidate_id": candidate_id,
            "example": candidate["example"],
            "unique_postings": candidate["unique_postings"],
            "proposal_plan_id": proposal["plan_id"],
            "label": proposal["label"],
            "decision": payload.decision,
            "payload": payload.model_dump(),
        })
        if len(planned) == limit:
            break
    identity = {
        "version": "name-only-bulk/v1", "discovery_id": discovery_id,
        "min_postings": min_postings, "limit": limit, "items": planned,
    }
    return {
        "preview_id": digest_json(identity),
        "discovery_id": discovery_id,
        "min_postings": min_postings,
        "limit": limit,
        "total": len(planned),
        "approve_new": sum(row["decision"] == "approve_new" for row in planned),
        "merge_alias": sum(row["decision"] == "merge_alias" for row in planned),
        "reject": sum(row["decision"] == "reject" for row in planned),
        "items": planned,
    }
