"""Versioned local technology vocabulary and explicit spelling aliases."""

from pathlib import Path
from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict, Field

from skillgap.core.config import settings

# What a learner would study, orthogonal to the domain `category`. Snapshots before
# local-skills/v5 carry no kind; omitting None keeps their serialized hashes unchanged.
SkillKind = Literal[
    "language", "framework", "tool", "skill", "concept", "methodology", "certification"
]
SKILL_KINDS: tuple[SkillKind, ...] = get_args(SkillKind)


class TechnologyTerm(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: str
    name: str
    category: str
    kind: SkillKind | None = Field(default=None, exclude_if=lambda value: value is None)
    aliases: list[str]
    # Names that are also ordinary words ("Cursor", "Helm") only count in their exact case.
    match_case: bool = Field(default=False, exclude_if=lambda value: not value)


class TechnologyVocabulary(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    version: str
    terms: list[TechnologyTerm]


VOCABULARY_PATH = settings.skill_taxonomy_file or Path(__file__).with_name("skill_taxonomy.json")
VOCABULARY = TechnologyVocabulary.model_validate_json(VOCABULARY_PATH.read_text(encoding="utf-8"))
TECHNOLOGY_TERMS = tuple(sorted(VOCABULARY.terms, key=lambda term: term.name.casefold()))
if len({term.id for term in TECHNOLOGY_TERMS}) != len(TECHNOLOGY_TERMS):
    raise ValueError("Technology vocabulary has duplicate IDs")
TAXONOMY_VERSION = VOCABULARY.version
SKILL_TERMS = tuple((term.id, term.name) for term in TECHNOLOGY_TERMS)
SKILL_IDS = frozenset(term.id for term in TECHNOLOGY_TERMS)
