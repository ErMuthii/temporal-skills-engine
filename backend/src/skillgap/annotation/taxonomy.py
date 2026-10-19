"""Versioned local technology vocabulary and explicit spelling aliases."""

from pathlib import Path

from pydantic import BaseModel, ConfigDict

from skillgap.core.config import settings


class TechnologyTerm(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: str
    name: str
    category: str
    aliases: list[str]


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
